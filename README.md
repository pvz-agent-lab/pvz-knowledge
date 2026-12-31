# pvz-knowledge
面向玩家与智能体的《植物大战僵尸》原版无尽模式机制、术语与可核验证据

## 阅读入口

- [无尽笔记](knowledge/无尽.md) 按阵型、机制和术语检索，保留原词条入口。
- [花园六炮](sources/花园六炮-3905354729.txt) 收录原帖定位、节选、配图链接及七条延伸阅读。
- [采集记录](sources/2026-12-31.tsv) 是一次局部运行的结果。仅 `saved` 表示本机保存了正文。当前 Wiki 连接超时，全站目录尚未抓完。
- `seeds.tsv` 每行是候选 URL、页面 ID。部分标题按词条名推定，重跑后需检查页面和命名空间。`references.tsv` 每行是来源 ID、章节、线索、目标地址，便于在上游页面不可用时直接查找站外资料。

## 采集和断点续跑

在仓库根目录使用 Python 3.12 运行。只使用可信配置，不在浏览器直接执行本地存档。

```sh
python -m pip install -r requirements.txt
python -m unittest -v
python collect.py
```

从 DokuWiki 站点地图、首页和补充入口广度遍历。配置见 `sources.json`，可用 `--config 文件名` 切换。站内页深度为 0，站外每次引用加 1，同站重定向不增加深度。`external_depth` 默认为 null，可填非负整数。`budget` 限制每轮新页面请求，另按域名查询 robots.txt。`delay` 和 `timeout` 单位为秒。每站配置允许的路径正则、正文 CSS 选择器、要保留的查询参数，可用 `parts` 指定楼层。未配置的站点仅登记链接。正文中发现的链接仍需人工判断相关性。

原始响应保存在 `.archive/<域名>/<URL摘要>/original.html`，同目录有可全文搜索的 `body.txt` 和包含标题、摘要校验值及引用关系的 `source.json`。图片只保留链接。跨平台使用固定长度目录名，重跑复用已保存页面，重新解析出链。可用下列命令检索本地归档。

```sh
rg --hidden -g body.txt '花园六炮|冰车' .archive
```

在 `.archive/index.json` 按 URL 找到 key。遇到访问限制时，可将有权保存的 UTF-8 网页正文 HTML 放到 `.archive/inbox/<key>.html`，运行 `python collect.py --offline` 重建索引。离线重建会把未缓存页面标为 pending，保留实测结果前先复制索引。导入文件优先于缓存。重跑只重试未保存的页面，已保存的页面如需更新可用同一导入流程。

## 整理原文

原始 HTML 可能带有与正文无关的用户信息，默认仅本机保留。逐页核对署名、版本、转载许可和正文完整性后，用以下命令生成 `originals/标题-摘要/body.txt` 和来源说明。站外引用各自核对许可。发布前检查输出和差异，避免导入广告、个人信息或失效提示。

```sh
python export.py .archive/域名/摘要 --author "原作者或页面历史链接" --license "许可名称和链接"
```
