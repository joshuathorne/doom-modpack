"""Build one channel of the mod pack: pick each mod's branch, pack it, zip the lot.

    python build.py --channel mainline           # clone from GitHub and build
    python build.py --channel dev --check        # print the fingerprint only
    python build.py --channel mainline --local E:/M.Doom/Addons/CUSTOM
    python build.py --channel dev --out DIR      # output folder, default dist/<channel>

Channels pick one branch per mod:
    mainline   the default branch (master)
    dev        mods.json "dev_branch" (develop); the default branch without one

GitHub access uses the deploy key in secret DEPLOY_KEY_<REPO> (SECRETS_JSON,
set by the workflow); a repo without one is read anonymously, which works for
a public repo. tools/deploy_keys.py creates the keys. --local reads the local
repos under <dir>, at their committed refs.

Each mod is packed by its own tools/pack.py <src> <out>, run as a process.

Writes into the output folder:
    <name>.zip / <name>-dev.zip   a folder of every pk3, LOAD_ORDER.txt, VERSIONS.txt
    pk3/*.pk3                     each pk3 on its own
    notes.md                      release notes, ending in the fingerprint
    fingerprint                   sha256 over mods.json, the channel and every commit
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


def run(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if p.returncode != 0:
        sys.stdout.write(p.stdout)
        sys.stderr.write(p.stderr)
        raise SystemExit('failed (%d): %s' % (p.returncode, ' '.join(cmd)))
    return p.stdout


def secret_name(repo):
    return 'DEPLOY_KEY_' + re.sub(r'[^A-Z0-9]', '_', repo.upper())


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
    """(branch, commit) this channel builds for one mod."""
    url, env = remotes.get(mod)
    p = subprocess.run(['git', 'ls-remote', '--symref', url, 'HEAD', 'refs/heads/*'],
                       capture_output=True, text=True, env=env)
    if p.returncode != 0:
        sys.stderr.write(p.stderr)
        raise SystemExit('%s: cannot read the repo. A private repo needs secret %s '
                         '(python tools/deploy_keys.py %s).'
                         % (mod['repo'], secret_name(mod['repo']), mod['repo']))
    default, heads = None, {}
    for line in p.stdout.splitlines():
        if line.startswith('ref: '):
            target, name = line[5:].split('\t')
            if name == 'HEAD':
                default = target[len('refs/heads/'):]
            continue
        sha, ref = line.split('\t')
        if ref.startswith('refs/heads/'):
            heads[ref[len('refs/heads/'):]] = sha
    if channel == 'dev' and dev_branch in heads:
        return dev_branch, heads[dev_branch]
    if default is None:
        raise SystemExit('%s: the repo has no default branch' % mod['repo'])
    return default, heads[default]


def fingerprint(manifest_bytes, channel, picks):
    h = hashlib.sha256(manifest_bytes)
    h.update(('channel %s\n' % channel).encode())
    for repo, ref, sha in picks:
        h.update(('%s %s %s\n' % (repo, ref, sha)).encode())
    return h.hexdigest()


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
    ap.add_argument('--local', help='read mods from <dir>/<mod dir> instead of GitHub')
    ap.add_argument('--out')
    args = ap.parse_args()
    channel = args.channel

    with open(os.path.join(HERE, 'mods.json'), 'rb') as fh:
        manifest_bytes = fh.read()
    manifest = json.loads(manifest_bytes)
    name, owner, mods = manifest['name'], manifest['owner'], manifest['mods']
    zipname = name if channel == 'mainline' else '%s-%s' % (name, channel)
    dev_branch = manifest.get('dev_branch', 'develop')
    secrets = json.loads(os.environ.get('SECRETS_JSON') or '{}')

    with tempfile.TemporaryDirectory() as work:
        keydir = os.path.join(work, '.keys')
        os.makedirs(keydir)
        remotes = Remotes(owner, args.local, keydir, secrets)
        picks = [resolve(m, remotes, channel, dev_branch) for m in mods]

        if args.check:
            print(fingerprint(manifest_bytes, channel,
                              [(m['repo'], r, s) for m, (r, s) in zip(mods, picks)]))
            return

        out = os.path.abspath(args.out or os.path.join(HERE, 'dist', channel))
        shutil.rmtree(out, ignore_errors=True)
        pk3dir = os.path.join(out, 'pk3')
        os.makedirs(pk3dir)

        rows = []
        for mod, (ref, _) in zip(mods, picks):
            url, env = remotes.get(mod)
            src = os.path.join(work, mod['repo'])
            run(['git', '-c', 'core.autocrlf=false', 'clone', '--quiet',
                 '--depth', '1', '--branch', ref, url, src], env=env)
            sha, date = run(['git', '-C', src, 'log', '-1', '--format=%H %cs']).split()
            pk3 = os.path.join(pk3dir, mod['pk3'])
            run([sys.executable, os.path.join(src, 'tools', 'pack.py'), src, pk3], cwd=src)
            entries = check_pk3(pk3)
            rows.append((mod, ref, sha, date))
            print('%-24s %-10s %s %s %6d entries %10d bytes'
                  % (mod['pk3'], ref, sha[:7], date, entries, os.path.getsize(pk3)))

    fp = fingerprint(manifest_bytes, channel, [(m['repo'], r, s) for m, r, s, _ in rows])
    stamp = time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())
    order = ['Load after Project Brutality and its add-ons, in this order:', '']
    order += [m['pk3'] for m in mods]
    versions = ['%s (%s), built %s' % (name, channel, stamp), '']
    versions += ['%-26s %-10s %s  %s' % (m['pk3'], ref, sha[:7], date)
                 for m, ref, sha, date in rows]

    zpath = os.path.join(out, zipname + '.zip')
    with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED) as z:
        for m in mods:
            z.write(os.path.join(pk3dir, m['pk3']), '%s/%s' % (zipname, m['pk3']))
        z.writestr('%s/LOAD_ORDER.txt' % zipname, '\r\n'.join(order) + '\r\n')
        z.writestr('%s/VERSIONS.txt' % zipname, '\r\n'.join(versions) + '\r\n')

    if channel == 'mainline':
        lead = 'Each mod at its %s branch.' % ('/'.join(sorted({r for _, r, _, _ in rows})))
    else:
        lead = ('Development build: each mod at its %s branch, or its default '
                'branch where it has none.' % dev_branch)
    notes = [lead, '',
             'Download **%s.zip** for every mod, or one pk3 below. '
             'Load order: `LOAD_ORDER.txt` in the zip.' % zipname, '',
             '| Mod | pk3 | Branch | Commit | Date |', '|---|---|---|---|---|']
    notes += ['| %s | `%s` | %s | `%s` | %s |' % (m['title'], m['pk3'], ref, sha[:7], date)
              for m, ref, sha, date in rows]
    notes += ['', '<!-- fingerprint: %s -->' % fp]
    with open(os.path.join(out, 'notes.md'), 'w', newline='\n') as fh:
        fh.write('\n'.join(notes) + '\n')
    with open(os.path.join(out, 'fingerprint'), 'w', newline='\n') as fh:
        fh.write(fp + '\n')

    print('\n%s  %d bytes, %d mods\nfingerprint %s'
          % (zpath, os.path.getsize(zpath), len(rows), fp))


if __name__ == '__main__':
    main()
