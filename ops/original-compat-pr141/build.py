"""Reproduce the verified PR64 Original site within the normal Pages environment."""
import argparse
from gzip import decompress
from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from time import sleep
from zipfile import ZipFile

import production_io as io
import release_archive
from checked_archive import bundle_artifact

SITE = 'https://blaghtayt-alt.github.io'
READER = '/Hadith-Bank/'
ALIASES = ('index.html','hadith-bank-reader.html')
DATA = 'hadith-bank-reader-data/'
HERE = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_bytes())


def digest(body):
    return sha256(body).hexdigest()


def public(path, size=None):
    req = Request(SITE+path,headers={'Cache-Control':'no-cache','User-Agent':'Hadith-Bank-Pages-verifier'})
    for attempt in range(5):
        try:
            with urlopen(req,timeout=40) as response:
                assert response.url==SITE+path
                result=response.read(size+1 if size is not None else -1)
            break
        except HTTPError as error:
            if error.code not in (429, 502, 503, 504) or attempt==4:
                raise
        except (TimeoutError, URLError):
            if attempt==4:
                raise
        sleep(2**attempt)
    if size is not None:
        assert len(result)==size,path
    return result


def gate(plan, mode, token):
    assert os.environ['GITHUB_REPOSITORY']=='blaghtayt-alt/Hadith-Bank'
    head = os.environ['GITHUB_SHA']
    assert re.fullmatch(r'[0-9a-f]{40}',head)
    assert io.json_http(io.REPOSITORY+'/git/ref/heads/main',token)['object']['sha']==head
    cohort = plan['previous'] if mode=='transition' else plan['canonical']
    info = json.loads(public(READER+'build-info.json'))
    assert (info['source_commit'],info['record_count'],info['search_sha256']) == (
        cohort['source'],cohort['records'],cohort['search'])
    for alias in ALIASES:
        assert digest(public(READER+alias,cohort['shell']['bytes']))==cohort['shell']['sha256']
    checks = plan['publicChecks'] if mode=='transition' else plan.get('rollbackPublicChecks',plan['publicChecks'])
    for row in checks:
        assert digest(public(row['url'],row['bytes']))==row['sha256'],row['url']


def obtain(path, row, token, fixture):
    if fixture is not None:
        assert fixture.stat().st_size==row['size_in_bytes'] and io.file_sha(fixture)==row['digest'].removeprefix('sha256:')
        return fixture
    output = path/row['name']
    if row.get('transport')=='github-release-asset':
        release_archive.download(row,output,token)
    else:
        io.download_artifact(row,output,token)
    return output


def old_bodies(archive, destination, expected):
    matched = set()
    with ZipFile(archive) as container:
        member, = [row for row in container.infolist() if not row.is_dir()]
        assert member.filename=='artifact.tar'
        with container.open(member) as stream,tarfile.open(fileobj=stream,mode='r|*') as contents:
            for item in contents:
                name = item.name.removeprefix('./')
                if name not in expected:
                    continue
                assert item.isfile() and name not in matched
                meta = expected[name]
                assert meta['bytes']==item.size
                save = destination/io.safe_relative(name)
                save.parent.mkdir(parents=True,exist_ok=True)
                with contents.extractfile(item) as body,save.open('xb') as output:
                    shutil.copyfileobj(body,output,1024**2)
                assert meta['sha256']==io.file_sha(save),name
                matched.add(name)
    assert matched==expected.keys()


def forward(url):
 directory,leaf=url.rsplit('/',1);assert url.startswith('/Hadith-Bank-pages-') and leaf.endswith('.html') and leaf.isascii()
 target=escape(leaf,quote=True)
 return (f'<!doctype html><meta charset=utf-8><title>Hadith Bank</title><base href="{escape(directory,quote=True)}/"><meta http-equiv=refresh content="0;url={target}#content"><link rel=canonical href="{target}"><a href="{target}#content">Open the full source page</a>\n').encode()

def transition(out, plan, prev, token, fixtures):
    current = plan['canonical']
    tree = out/'canonical'
    inv = obtain(out,current['inventory'],token,fixtures[1])
    packed_source = obtain(out,current['archive'],token,fixtures[2])
    header, files = io.read_inventory(inv)
    assert header['source_commit']==current['source']
    files = {p:r for p,r in files.items() if p not in current['omit']}
    assert io.unpack_site(packed_source,tree,files)==files.keys()
    entries = {p:{**r,'file':tree/p} for p,r in files.items() if not p.startswith(DATA)}
    packed_layout = decompress((HERE/'layout.json.gz').read_bytes())
    assert digest(packed_layout)==plan['layoutSHA256']
    layout = json.loads(packed_layout)
    for p in layout['legacy']:
        assert io.safe_relative(p).startswith(DATA)
    old_bodies(prev,out/'retained',layout['legacy'])
    for path,row in layout['legacy'].items():
        entries[path] = {**row,'file':out/'retained'/path}
    rendered = decompress((HERE/'reader.html.gz').read_bytes())
    shell = current['shell']
    assert (len(rendered),digest(rendered))==(shell['bytes'],shell['sha256'])
    shell_path = out/'reader.html'
    shell_path.write_bytes(rendered)
    for p in ALIASES:
        entries[p] = {**shell,'file':shell_path}
    for p,uri in layout['forwarded'].items():
        assert io.safe_relative(p).startswith('hadith/') and p.endswith('.html') and p in entries
        hosts = '|'.join(str(int(n)) for n in plan.get('staticHosts',[4,5]))
        assert re.fullmatch(r'/Hadith-Bank-pages-(?:'+hosts+r')/releases/[0-9a-f]{64}/static/.+',uri)
        assert uri.endswith('/static/'+p)
        body = forward(uri)
        file = out/'forwards'/p
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_bytes(body)
        entries[p] = {'bytes':len(body),'sha256':digest(body),'file':file}
    package = plan['original']
    actual = bundle_artifact(entries,package['expandedBytes'],out/'artifact.tar')
    assert {k:v for k,v in actual.items() if k!='file'}==package
    return actual


def rollback(out, previous, packed):
    with ZipFile(packed) as container:
        member, = [row for row in container.infolist() if not row.is_dir()]
        assert member.filename=='artifact.tar'
        with container.open(member) as src,(out/'artifact.tar').open('xb') as dst:
            shutil.copyfileobj(src,dst,1024**2)
    exact = io.file_sha(out/'artifact.tar')
    assert exact==previous['artifactTarSHA256']
    return {'tarSHA256':exact,'expandedBytes':previous['publishedBodyBytes'],'allPackagedBodiesExact':True}


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--mode',required=True,choices=('transition','rollback'))
    args.add_argument('--output',type=Path)
    args.add_argument('--check-live',action='store_true')
    args.add_argument('--fixtures',type=Path,nargs=3)
    opts = args.parse_args()
    plan = read(HERE/'plan.json')
    token = None if opts.fixtures else os.environ['GH_TOKEN']
    if not opts.fixtures:
        gate(plan,opts.mode,token)
    if opts.check_live:
        assert not opts.fixtures
        return
    out = opts.output
    out.mkdir()
    fixtures = opts.fixtures or (None,None,None)
    last = obtain(out,plan['previous']['archive'],token,fixtures[0])
    result = (transition(out,plan,last,token,fixtures) if opts.mode=='transition'
              else rollback(out,plan['previous'],last))
    result.update(mode=opts.mode,source=plan['canonical' if opts.mode=='transition' else 'previous']['source'])
    (out/'packaged.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result),flush=True)


if __name__=='__main__':
    main()
