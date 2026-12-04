from hashlib import sha256, file_digest
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener
from zipfile import ZipFile
import argparse, json, os

REPO = "blaghtayt-alt/Hadith-Bank"
TAG = "reader-original-pr91-rollback-43a68d96"
NAME = "pr91-original-rollback.zip"
URL = f"https://github.com/{REPO}/releases/download/{TAG}/{NAME}"
ZIP_BYTES = 804079494
ZIP_SHA = "6ffa5543127c167a47b3b169c7c55b1619f5f1577f4501c006cbfb9a4007d422"
TAR_BYTES = 938373120
TAR_SHA = "43a68d961439d570a0961c57dc228bc9bc02e0eba818f708fe8713a61d2d7733"

def allowed(url):
    value = urlsplit(url)
    return (value.scheme == "https" and value.port in (None,443)
            and value.username is None and value.password is None
            and value.hostname in ("github.com","release-assets.githubusercontent.com","objects.githubusercontent.com"))

class GitHubRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if not allowed(newurl):
            raise ValueError("Unexpected release download redirect")
        return super().redirect_request(request, fp, code, msg, headers, newurl)

def file_sha(path):
    with path.open("rb") as body:
        return file_digest(body,"sha256").hexdigest()

def download(path):
    opener = build_opener(GitHubRedirects())
    n = 0
    h = sha256()
    with opener.open(Request(URL,headers={"User-Agent":"Hadith-Bank-rollback-verifier"}),timeout=60) as result:
        assert result.status==200 and allowed(result.url)
        with path.open("xb") as target:
            while body := result.read(4*1024**2):
                n += len(body)
                if n>ZIP_BYTES:
                    raise ValueError("Release asset exceeds pinned ZIP length")
                h.update(body)
                target.write(body)
    assert n==ZIP_BYTES and h.hexdigest()==ZIP_SHA
    return urlsplit(result.url).hostname

def main():
    args=argparse.ArgumentParser()
    args.add_argument("out",type=Path)
    args.add_argument("--local-file",type=Path)
    options=args.parse_args()
    options.out.mkdir(exist_ok=False,parents=True)
    data=options.local_file or (options.out/NAME)
    final_host=None if options.local_file else download(data)
    assert data.stat().st_size==ZIP_BYTES and file_sha(data)==ZIP_SHA
    with ZipFile(data) as z:
        assert z.namelist()==["artifact.tar"]
        assert z.getinfo("artifact.tar").file_size==TAR_BYTES
        with z.open("artifact.tar") as tar:
            assert file_digest(tar,"sha256").hexdigest()==TAR_SHA
    receipt={"type":"local-fixture" if options.local_file else "github-actions-runner",
             "runId":os.environ.get("GITHUB_RUN_ID"),"workflowSHA":os.environ.get("GITHUB_SHA"),
             "ref":os.environ.get("GITHUB_REF"),"downloadURL":URL,"downloadFinalHost":final_host,
             "zipBytes":ZIP_BYTES,"zipSHA256":ZIP_SHA,"tarBytes":TAR_BYTES,"tarSHA256":TAR_SHA}
    (options.out/"runner-receipt.json").write_text(json.dumps(receipt,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(receipt,indent=2),flush=True)
if __name__=="__main__":
    main()
