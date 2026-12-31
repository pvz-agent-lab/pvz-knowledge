import json
from pathlib import Path
import tempfile
import unittest

from collect import crawl, canonical
from export import export

HOME = "https://wiki.pvz1.com/"
A = "https://www.bilibili.com/read/cv1/"
B = "https://www.bilibili.com/opus/2"
C = "https://tieba.baidu.com/p/3"


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = json.loads(Path("sources.json").read_text("utf8"))
        self.cfg["seeds"] = [HOME]
        self.pages = {
            HOME: f'<main><h1>示例</h1><nav><a href="{C}">导航</a></nav>'
                  f'<a href="{A}?from=test">正文</a><a href="{A}#note">脚注</a></main>'.encode(),
            A: B,
            B: f'<article><a href="{C}">来源</a></article>'.encode(),
            C: f'<div id="j_p_postlist"><a href="{HOME}">返回</a></div>'.encode()
        }

    def test_cycle_and_repeat(self):
        rows = crawl(self.cfg, self.root, self.pages.__getitem__)
        self.assertEqual(len(rows), 4)
        self.assertEqual(len(rows[HOME]["refs"]), 2)
        self.assertEqual(rows[C]["depth"], 2)
        self.assertEqual(rows, crawl(self.cfg, self.root, self.fail))
        self.assertEqual(next(self.root.glob("wiki*/*/original.html")).read_bytes(), self.pages[HOME])

    def test_depth_and_redirect(self):
        self.cfg["external_depth"] = 1
        rows = crawl(self.cfg, self.root, self.pages.__getitem__)
        self.assertEqual(rows[B]["status"], "saved")
        self.assertEqual(rows[C]["status"], "depth_limit")

    def test_redirect_checks_host(self):
        self.pages[A] = "https://outside.invalid/page"
        rows = crawl(self.cfg, self.root, self.pages.__getitem__)
        self.assertEqual(rows[self.pages[A]]["status"], "index_only")

    def test_retry_and_import(self):
        self.pages[B] = '<title>验证码</title><article>wrong</article>'.encode()
        rows = crawl(self.cfg, self.root, self.pages.__getitem__)
        self.assertEqual(rows[B]["status"], "verification_required")
        (self.root / "inbox").mkdir()
        (self.root / "inbox" / (rows[B]["key"] + ".html")).write_bytes(b"<article>ok</article>")
        self.assertEqual(crawl(self.cfg, self.root, self.fail)[B]["status"], "saved")

    def test_index_and_budget(self):
        self.pages[HOME] = b'<div id="index__tree"><a href="?idx=a&amp;do=index">a</a></div>'
        self.cfg["budget"] = 1
        rows = crawl(self.cfg, self.root, self.pages.__getitem__)
        url = HOME + "doku.php?do=index&idx=a"
        self.assertEqual(rows[url]["status"], "pending")
        self.pages[url] = b'<main><a href="?id=x">x</a></main>'
        self.assertEqual(crawl(self.cfg, self.root, self.pages.__getitem__)[url]["status"], "saved")

    def test_namespace(self):
        self.assertEqual(canonical(HOME, "?id=:Foo%3Abar#ref", self.cfg),
                         HOME + "doku.php?id=foo:bar")
        self.assertIsNone(canonical(HOME, "?id=abc&do=edit", self.cfg))

    def test_export_and_tamper_check(self):
        crawl(self.cfg, self.root, self.pages.__getitem__)
        folder = next(self.root.glob("wiki*/*/source.json")).parent
        target = export(folder, self.root / "output", "测试", "测试许可")
        self.assertEqual({p.name for p in target.iterdir()}, {"body.txt", "source.json"})
        (folder / "original.html").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            export(folder, self.root / "output", "测试", "测试许可")

    def test_forum(self):
        self.pages[C] = b'<div id="j_p_postlist"><nav>skip</nav><div class="d_post_content" id="post_1"><a href="https://jump.invalid/">http://tieba.baidu.com/p/9</a></div></div>'
        self.pages["https://tieba.baidu.com/p/9"] = b"<title>captcha</title>"
        rows = crawl(self.cfg, self.root, self.pages.__getitem__)
        self.assertEqual(rows[C]["refs"][0]["section"], "post_1")
        self.assertEqual(rows["https://tieba.baidu.com/p/9"]["status"], "verification_required")
