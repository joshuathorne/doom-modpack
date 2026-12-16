"""Build one channel of the mod pack: pick each mod's ref, pack it, zip the lot.

    python build.py --channel mainline           # fetch from GitHub and build
    python build.py --channel dev --check        # print the fingerprint only
    python build.py --channel dev --local E:/M.Doom/Addons/CUSTOM
    python build.py --channel mainline --out DIR # output folder, default dist/<channel>

mods.json entries, in load order:
    own mod        "repo", "pk3", "title"; "dir" when the local folder differs
    included mod   also "owner", "ref" (a pinned commit), "skip", "patches",
                   "credit", "license", "changes"

Channels:
    mainline   each own mod at its highest version tag (v1.2.0, 1.2); a mod
               with none is left out, and with none at all nothing is built
    dev        each own mod at mods.json "dev_branch" (develop), or its
               default branch without one
    Included mods build at their pinned commit, patched, in both channels.

GitHub access uses the deploy key in secret DEPLOY_KEY_<REPO> (SECRETS_JSON,
set by the workflow); a repo without one is read anonymously, which works for
a public repo. tools/deploy_keys.py creates the keys. --local reads own mods
from the local repos under <dir>, at their committed refs.

An own mod is packed by its tools/pack.py <src> <out>, run as a process; an
included mod by pack_tree() below.

Writes into the output folder:
    <name>.zip / <name>-dev.zip   a folder of every pk3, LOAD_ORDER.txt,
                                  VERSIONS.txt and CREDITS.txt
    pk3/*.pk3                     each pk3 on its own
    notes.md                      release notes, ending in the fingerprint
    fingerprint                   sha256 over mods.json, patches, the channel
                                  and every commit
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PK3_ENTRY_LIMIT = 65535
VERSION_TAG = re.compile(r'^v?(\d+(?:\.\d+)*)$')
NONE = 'none'    # --check output when a channel has nothing to build


def run(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if p.returncode != 0:
        sys.stdout.write(p.stdout)
        sys.stderr.write(p.stderr)
        raise SystemExit('failed (%d): %s' % (p.returncode, ' '.join(cmd)))
    return p.stdout


def secret_name(repo):
    return 'DEPLOY_KEY_' + re.sub(r'[^A-Z0-9]', '_', repo.upper())


def included(mod):
    return 'ref' in mod


def github_known_hosts(path):
    """GitHub's SSH host keys from its API, so host checking stays strict."""
    req = urllib.request.Request('https://api.github.com/meta',
                                 headers={'User-Agent': 'modpack-build'})
    token = os.environ.get('GH_TOKEN')
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    with urllib.request.urlopen(req, timeout=30) as r:
        keys = json.load(r)['ssh_keys']
    with open(path, 'w', newline='\n') as fh:
        for k in keys:
            fh.write('github.com %s\n' % k)


class Remotes:
    """URL and git environment for each mod, local or on GitHub."""

    def __init__(self, owner, local_root, keydir, secrets):
        self.owner, self.local_root = owner, local_root
        self.keydir, self.secrets = keydir, secrets
        if not local_root:
            github_known_hosts(os.path.join(keydir, 'known_hosts'))

    def get(self, mod):
        env = dict(os.environ, GIT_TERMINAL_PROMPT='0')
        if included(mod):
            return 'https://github.com/%s/%s.git' % (mod['owner'], mod['repo']), env
        if self.local_root:
            path = os.path.abspath(os.path.join(self.local_root, mod.get('dir', mod['repo'])))
            return 'file:///' + path.replace(os.sep, '/').lstrip('/'), env
        key = self.secrets.get(secret_name(mod['repo']))
        if not key:
            return 'https://github.com/%s/%s.git' % (self.owner, mod['repo']), env
        kpath = os.path.join(self.keydir, mod['repo'])
        if not os.path.exists(kpath):
            with open(kpath, 'w', newline='\n') as fh:
                fh.write(key.strip() + '\n')
            os.chmod(kpath, 0o600)
        env['GIT_SSH_COMMAND'] = (
            'ssh -i %s -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes '
            '-o UserKnownHostsFile=%s' % (kpath, os.path.join(self.keydir, 'known_hosts')))
        return 'git@github.com:%s/%s.git' % (self.owner, mod['repo']), env


def resolve(mod, remotes, channel, dev_branch):
    """(ref name, commit) this channel builds for one mod, or None to leave it out."""
    if included(mod):
        return 'pinned', mod['ref']
    url, env = remotes.get(mod)
    p = subprocess.run(['git', 'ls-remote', '--symref', url,
                        'HEAD', 'refs/heads/*', 'refs/tags/*'],
                       capture_output=True, text=True, env=env)
    if p.returncode != 0:
        sys.stderr.write(p.stderr)
        raise SystemExit('%s: cannot read the repo. A private repo needs secret %s '
                         '(python tools/deploy_keys.py %s).'
                         % (mod['repo'], secret_name(mod['repo']), mod['repo']))
    default, heads, tags = None, {}, {}
    for line in p.stdout.splitlines():
        if line.startswith('ref: '):
            target, name = line[5:].split('\t')
            if name == 'HEAD':
                default = target[len('refs/heads/'):]
            continue
        sha, ref = line.split('\t')
        if ref.startswith('refs/heads/'):
            heads[ref[len('refs/heads/'):]] = sha
        elif ref.startswith('refs/tags/'):
            tag = ref[len('refs/tags/'):]
            if tag.endswith('^{}'):
                tags[tag[:-3]] = sha        # an annotated tag's commit
            else:
                tags.setdefault(tag, sha)
    if channel == 'mainline':
        versions = [(tuple(int(x) for x in m.group(1).split('.')), t)
                    for t in tags for m in [VERSION_TAG.match(t)] if m]
        if not versions:
            return None
        tag = max(versions)[1]
        return tag, tags[tag]
    if dev_branch in heads:
        return dev_branch, heads[dev_branch]
    if default is None:
        raise SystemExit('%s: the repo has no default branch' % mod['repo'])
    return default, heads[default]


def fingerprint(manifest_bytes, patch_bytes, channel, picks):
    h = hashlib.sha256(manifest_bytes + patch_bytes)
    h.update(('channel %s\n' % channel).encode())
    for repo, ref, sha in picks:
        h.update(('%s %s %s\n' % (repo, ref, sha)).encode())
    return h.hexdigest()


def fetch(mod, ref, sha, remotes, dest):
    """Check out one mod's chosen commit into dest, with its patches applied."""
    url, env = remotes.get(mod)
    if included(mod):
        run(['git', 'init', '-q', dest])
        run(['git', '-C', dest, 'config', 'core.autocrlf', 'false'])
        run(['git', '-C', dest, 'fetch', '-q', '--depth', '1', url, sha], env=env)
        run(['git', '-C', dest, 'checkout', '-q', 'FETCH_HEAD'])
        for patch in mod.get('patches', []):
            run(['git', '-C', dest, 'apply', os.path.join(HERE, patch)])
    else:
        run(['git', '-c', 'core.autocrlf=false', 'clone', '--quiet',
             '--depth', '1', '--branch', ref, url, dest], env=env)


def pack_tree(src, out, skip):
    """Zip a mod tree as its author ships it: every file but git's and `skip`."""
    files = []
    for root, dirs, fs in os.walk(src):
        dirs[:] = [d for d in dirs if d not in ('.git', '.github')]
        for f in fs:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, src).replace(os.sep, '/')
            if rel not in skip and f != '.gitattributes':
                files.append((rel, full))
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for rel, full in sorted(files):
            z.write(full, rel)


def check_pk3(path):
    with zipfile.ZipFile(path) as z:
        bad = z.testzip()
        if bad:
            raise SystemExit('%s: corrupt entry %s' % (path, bad))
        names = z.namelist()
    if not names:
        raise SystemExit('%s: empty' % path)
    if len(names) > PK3_ENTRY_LIMIT:
        raise SystemExit('%s: %d entries, over the %d the engine indexes'
                         % (path, len(names), PK3_ENTRY_LIMIT))
    leaked = [n for n in names if n.startswith(('.git/', 'tools/'))]
    if leaked:
        raise SystemExit('%s: source-side entries packed: %s' % (path, leaked[:5]))
    return len(names)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--channel', choices=('mainline', 'dev'), required=True)
    ap.add_argument('--check', action='store_true', help='print the fingerprint only')
    ap.add_argument('--local', help='read own mods from <dir>/<mod dir> instead of GitHub')
    ap.add_argument('--out')
    args = ap.parse_args()
    channel = args.channel

    with open(os.path.join(HERE, 'mods.json'), 'rb') as fh:
        manifest_bytes = fh.read()
    manifest = json.loads(manifest_bytes)
    name, owner, mods = manifest['name'], manifest['owner'], manifest['mods']
    dev_branch = manifest.get('dev_branch', 'develop')
    zipname = name if channel == 'mainline' else '%s-%s' % (name, channel)
    secrets = json.loads(os.environ.get('SECRETS_JSON') or '{}')
    patch_bytes = b''
    for m in mods:
        for patch in m.get('patches', []):
            with open(os.path.join(HERE, patch), 'rb') as fh:
                patch_bytes += fh.read()

    with tempfile.TemporaryDirectory() as work:
        keydir = os.path.join(work, '.keys')
        os.makedirs(keydir)
        remotes = Remotes(owner, args.local, keydir, secrets)
        picks = [(m, resolve(m, remotes, channel, dev_branch)) for m in mods]
        chosen = [(m, p) for m, p in picks if p]
        left_out = [m for m, p in picks if not p]
        if not any(not included(m) for m, _ in chosen):
            print(NONE if args.check else '%s: no mod has a release yet' % channel)
            return

        if args.check:
            print(fingerprint(manifest_bytes, patch_bytes, channel,
                              [(m['repo'], r, s) for m, (r, s) in chosen]))
            return

        out = os.path.abspath(args.out or os.path.join(HERE, 'dist', channel))
        shutil.rmtree(out, ignore_errors=True)
        pk3dir = os.path.join(out, 'pk3')
        os.makedirs(pk3dir)

        rows = []
        for mod, (ref, sha) in chosen:
            src = os.path.join(work, mod['repo'])
            fetch(mod, ref, sha, remotes, src)
            sha, date = run(['git', '-C', src, 'log', '-1', '--format=%H %cs']).split()
            pk3 = os.path.join(pk3dir, mod['pk3'])
            if included(mod):
                pack_tree(src, pk3, set(mod.get('skip', [])))
            else:
                run([sys.executable, os.path.join(src, 'tools', 'pack.py'), src, pk3], cwd=src)
            entries = check_pk3(pk3)
            rows.append((mod, ref, sha, date))
            print('%-24s %-10s %s %s %6d entries %10d bytes'
                  % (mod['pk3'], ref, sha[:7], date, entries, os.path.getsize(pk3)))

    fp = fingerprint(manifest_bytes, patch_bytes, channel,
                     [(m['repo'], r, s) for m, r, s, _ in rows])
    stamp = time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())
    order = ['Load after Project Brutality and its add-ons, in this order:', '']
    order += [m['pk3'] for m, _, _, _ in rows]
    versions = ['%s (%s), built %s' % (name, channel, stamp), '']
    versions += ['%-26s %-10s %s  %s' % (m['pk3'], ref, sha[:7], date)
                 for m, ref, sha, date in rows]
    credits = ['Mods by other authors in this pack', '']
    for m, _, sha, _ in rows:
        if included(m):
            credits += ['%s (%s)' % (m['title'], m['pk3']),
                        '  %s' % m['credit'],
                        '  License: %s' % m['license'],
                        '  Built from commit %s' % sha[:7]]
            if m.get('changes'):
                credits.append('  Changed: %s' % m['changes'])
            credits.append('')

    zpath = os.path.join(out, zipname + '.zip')
    with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED) as z:
        for m, _, _, _ in rows:
            z.write(os.path.join(pk3dir, m['pk3']), '%s/%s' % (zipname, m['pk3']))
        for fname, lines in (('LOAD_ORDER.txt', order), ('VERSIONS.txt', versions),
                             ('CREDITS.txt', credits)):
            z.writestr('%s/%s' % (zipname, fname), '\r\n'.join(lines) + '\r\n')

    if channel == 'mainline':
        lead = 'Each mod at its newest release.'
    else:
        lead = ('Development build: each mod at its %s branch, or its default '
                'branch where it has none.' % dev_branch)
    notes = [lead, '',
             'Download **%s.zip** for every mod, or one pk3 below. '
             'Load order: `LOAD_ORDER.txt` in the zip.' % zipname, '',
             '| Mod | pk3 | Version | Commit | Date |', '|---|---|---|---|---|']
    notes += ['| %s | `%s` | %s | `%s` | %s |' % (m['title'], m['pk3'], ref, sha[:7], date)
              for m, ref, sha, date in rows]
    if left_out:
        notes += ['', 'In the dev build until their first release: %s.'
                  % ', '.join(m['title'] for m in left_out)]
    for m, _, _, _ in rows:
        if included(m):
            notes += ['', '%s: %s. License: %s.%s'
                      % (m['title'], m['credit'], m['license'],
                         ' Changed: %s' % m['changes'] if m.get('changes') else '')]
    notes += ['', '<!-- fingerprint: %s -->' % fp]
    with open(os.path.join(out, 'notes.md'), 'w', newline='\n') as fh:
        fh.write('\n'.join(notes) + '\n')
    with open(os.path.join(out, 'fingerprint'), 'w', newline='\n') as fh:
        fh.write(fp + '\n')

    print('\n%s  %d bytes, %d mods\nfingerprint %s'
          % (zpath, os.path.getsize(zpath), len(rows), fp))


if __name__ == '__main__':
    main()
