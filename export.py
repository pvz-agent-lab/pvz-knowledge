"""Export reviewed text with attribution. Never copy executable page markup."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re


def export(folder, output, author, license_note):
    meta = json.loads((folder / "source.json").read_text("utf8"))
    raw = (folder / "original.html").read_bytes()
    if sha256(raw).hexdigest() != meta["sha256"]:
        raise ValueError("snapshot changed")
    title = re.sub(r'[^\w-]+', "_", meta["title"])[:48]
    target = output / (title + "-" + meta["key"])
    target.mkdir(parents=True, exist_ok=True)
    (target / "body.txt").write_bytes((folder / "body.txt").read_bytes())
    info = {k: meta[k] for k in ("title", "url", "sha256")}
    info.update(author=author, license=license_note, changes="提取页面正文，移除导航等元素，图片保留地址。")
    (target / "source.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n",
                                        encoding="utf8")
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--author", required=True)
    parser.add_argument("--license", required=True)
    args = parser.parse_args()
    print(export(args.folder, Path("originals"), args.author, args.license))
