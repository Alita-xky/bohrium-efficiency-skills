# 样例答案表

`sample/` 是一篇虚构的小论文（检索增强能否帮小模型答科学题），引用的都是真实论文，结果文件和投稿包是编造的。下面是故意埋进去的问题，以及插件应给出的结论。`node test/check_sample.mjs` 会逐条对照 `sample/.claim-ledger/ledger.json` 打勾。

| 编号 | 埋入的问题 | 位置 | 应查出为 |
|---|---|---|---|
| R1 | RAG 论文漏了最后一位作者 Douwe Kiela | refs.bib `lewis2020rag` | 参考文献：漏作者（漏 1～2 人时标“有出入”并提示可能是 arXiv 版本差异；先与 arXiv 第一版核对） |
| R2 | DPR 年份写成 2019（实为 2020） | `karpukhin2020dpr` | 参考文献：有出入（年份） |
| R3 | RETRO 的 arXiv 编号写成了 CoT 论文的编号 2201.11903 | `borgeaud2021retro` | 参考文献：错误（编号指向另一篇） |
| R4 | 编造的论文 | `zhang2025sciretrieve` | 参考文献：错误（查不到） |
| C1 | 说 DPR“提出了基于 BM25 的稀疏检索器”（原文是稠密检索，BM25 是对比基线） | main.tex 第 10 行 | 引用支持：与原文相反 / 原文未提及（需模型） |
| C2 | 引用编造论文的那句 | main.tex 第 13 行 | 引用支持：无原文 |
| N1 | 表中 7B RAG+CoT 写 56.7，结果文件是 0.561 | 表 1 | 数字：数对不上，应印 56.1 |
| N2 | “CoT 多 2.3 分”是两数相减，结果文件没存 | main.tex 第 35 行 | 数字：无出处 |
| N3 | Cohen's kappa 0.81 没有任何结果文件 | main.tex 第 17 行 | 数字：无出处 |
| S1 | 13B RAG+CoT 标了星号，但检验 p=0.21 | 表 1 | 比较：星号不成立 |
| S2 | 正文说“significantly better (p=0.21)” | main.tex 第 34 行 | 比较：不显著却当差异 |
| P1 | “两位标注者独立标注了全部 500 条”，没有标注记录 | main.tex 第 17 行 | 过程说法：缺记录（有模型时）/ 请人看（无模型时） |
| K1 | 配置文件里有 API 密钥（假的，由 `node sample/plant_secret.mjs` 生成） | package/config.yaml | 投稿包：密钥（输出中已打码） |
| K2 | 致谢、姓名、非匿名 GitHub 链接 | package/main.tex | 投稿包：致谢 / 姓名 / 非匿名链接 |
| K3 | 训练日志里有本机路径 | package/train.log | 投稿包：本机路径 + 编译/缓存文件 |

不应报错的（用来看误报）：`wei2022cot`、`touvron2023llama2` 两条文献；表 1 其余 5 个数；7B RAG、13B RAG 两个星号；正文的 41.2%、53.8%、p=0.0004。
