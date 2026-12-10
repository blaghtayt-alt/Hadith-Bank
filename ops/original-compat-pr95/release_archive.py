"""Read a specific published Release asset while binding ID, URL, length and hash."""
from hashlib import sha256
from urllib.parse import urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener
import re
import production_io as io

REPO = "blaghtayt-alt/Hadith-Bank"
HOSTS = {"github.com","release-assets.githubusercontent.com","objects.githubusercontent.com"}

def allowed(url):
    value = urlsplit(url)
    return (value.scheme == "https" and value.port in (None,443) and
            value.username is None and value.password is None and value.hostname in HOSTS)

class ReleaseRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        if not allowed(newurl):
            raise ValueError("Unexpected release asset redirect")
        return super().redirect_request(request, fp, code, msg, headers, newurl)

def download(row, output, token):
    tag, name = row["tag"], row["name"]
    expected_url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
    if not (re.fullmatch(r"reader-original-pr\d+-rollback-[a-f0-9]{8}",tag)
            and re.fullmatch(r"pr\d+-original-rollback\.zip",name) and row["url"]==expected_url
            and type(row["id"]) is int and type(row["releaseId"]) is int
            and re.fullmatch(r"sha256:[a-f0-9]{64}",row["digest"]) and 0<row["size_in_bytes"]<2**31):
        raise ValueError("Invalid release asset pin")
    published=io.json_http(f"{io.REPOSITORY}/releases/tags/{tag}",token)
    metadata=io.json_http(f"{io.REPOSITORY}/releases/assets/{row['id']}",token)
    if (published["draft"] or published["id"]!=row["releaseId"] or
        row["id"] not in {asset["id"] for asset in published["assets"]} or
        (metadata["state"],metadata["name"],metadata["size"],metadata["digest"],metadata["browser_download_url"])!=
        ("uploaded",name,row["size_in_bytes"],row["digest"],expected_url)):
        raise ValueError("Published release asset metadata differs from the pin")
    size, expected=row["size_in_bytes"],row["digest"].removeprefix("sha256:")
    if not output.exists():
        partial=output.with_suffix(".part")
        h,n=sha256(),0
        opener=build_opener(ReleaseRedirects())
        with opener.open(Request(expected_url,headers={"User-Agent":"Hadith-Bank-rollback-fetcher"}),timeout=60) as stream:
            if stream.status!=200 or not allowed(stream.url):
                raise ValueError("Unexpected release asset response")
            with partial.open("xb") as file:
                while body:=stream.read(4*1024**2):
                    n+=len(body)
                    if n>size:
                        raise ValueError("Release asset exceeds pinned length")
                    h.update(body)
                    file.write(body)
        if n!=size or h.hexdigest()!=expected:
            raise ValueError("Release asset differs from its pinned bytes")
        partial.rename(output)
    if output.stat().st_size!=size or io.file_sha(output)!=expected:
        raise ValueError("Cached release asset differs from its pin")
