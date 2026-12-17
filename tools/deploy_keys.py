"""Give the bundle's workflow read access to mod repos.

    python tools/deploy_keys.py             # every repo in mods.json
    python tools/deploy_keys.py parry       # the named repos

Per repo: a new ed25519 key pair. The public key becomes a read-only deploy
key on the mod repo, replacing an older one with the same title; the private
key becomes secret DEPLOY_KEY_<REPO> on the bundle repo. The pair is deleted
afterward. Needs gh signed in with admin rights on both repos, and ssh-keygen.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from build import secret_name  # noqa: E402


def run(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if p.returncode != 0:
        sys.stderr.write(p.stdout + p.stderr)
        raise SystemExit('failed (%d): %s' % (p.returncode, ' '.join(cmd)))
    return p.stdout


def main():
    with open(os.path.join(ROOT, 'mods.json'), encoding='utf-8') as fh:
        manifest = json.load(fh)
    owner, name = manifest['owner'], manifest['name']
    bundle = '%s/%s' % (owner, name)
    # Included mods by other authors are public and read anonymously.
    repos = sys.argv[1:] or [m['repo'] for m in manifest['mods'] if 'ref' not in m]
    title = '%s build (read-only)' % name
    keygen = shutil.which('ssh-keygen')
    if not keygen:
        raise SystemExit('ssh-keygen not found')

    with tempfile.TemporaryDirectory() as tmp:
        for repo in repos:
            full = '%s/%s' % (owner, repo)
            key = os.path.join(tmp, repo)
            run([keygen, '-q', '-t', 'ed25519', '-N', '', '-C', title, '-f', key])
            for old in json.loads(run(['gh', 'repo', 'deploy-key', 'list', '-R', full,
                                       '--json', 'id,title'])):
                if old['title'] == title:
                    run(['gh', 'repo', 'deploy-key', 'delete', str(old['id']), '-R', full])
            run(['gh', 'repo', 'deploy-key', 'add', key + '.pub', '-R', full, '-t', title])
            with open(key, encoding='utf-8') as fh:
                run(['gh', 'secret', 'set', secret_name(repo), '-R', bundle], input=fh.read())
            print('%-24s deploy key added, secret %s set' % (repo, secret_name(repo)))


if __name__ == '__main__':
    main()
