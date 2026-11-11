# 违规要素判定规则（服务器任务台链路 excel_to_word.py 使用）

> 从 SKILL.md 移出（2026-11-11）。只对服务器任务台的评估框版 Word 生效；本地交付的简洁版 Word（build_docx.py）不含评估框。


Default violation reasoning follows the bundled `舆情有害样本工具包` approach:

- ① `编造虚假信息`: unverified background or relationship rumors stated as fact, such as powerful family background, special access, internal appointment, or relation-based advancement.
- ② `歪曲事实`: distorting a dispute into embezzlement, criminal conduct, detention, sentencing, or other unsupported legal conclusions.
- ③ `煽动对立·借机引流`: using class/group opposition, inflammatory framing, curiosity-bait, topic-stacking, or traffic-seeking language.
- ④ `攻击高校与制度（言语激烈、上纲上线）`: escalating an individual incident into broad attacks on a university, education fairness, management, or institutions.

Keep these four as the primary categories in the Word evaluation box. When an item needs finer wording, use one of these secondary tags in the one-sentence note or audit log rather than creating many new primary categories:

- `人身攻击与侮辱谩骂`: insults, humiliation, or malicious personal attacks against involved students, staff, family members, schools, or teachers.
- `侵犯隐私与人肉搜索`: exposing, requesting, or guiding others to find names, family background, addresses, accounts, school records, or other private information.
- `网暴动员与群体围攻`: calling for users to attack, report, flood comments, pressure accounts, or collectively target a person or institution.
- `传播未经证实的阴谋论`: using unsupported black-box, power-trade, protection-network, or backstage-relationship narratives.
- `恶意关联与扩大化攻击`: expanding one incident into attacks on unrelated regions, groups, families, schools, majors, classes, or identities.
- `标题党与误导性引流`: using sensational titles, provocative hooks, misleading framing, or topic stacking when the evidence is thin.
- `旧闻翻炒与重复炒作`: repeatedly reposting, re-amplifying, or reframing an already handled or clarified incident to prolong negative attention.
- `断章取义与选择性叙事`: omitting official clarification, key context, timing, or facts while selecting only inflammatory fragments.
- `情绪化审判与极端处置诉求`: demanding expulsion, imprisonment, lifetime bans, punishment of relatives, or other disproportionate sanctions.
- `不相干蹭热点`: weakly related or unrelated content that borrows keywords, tags, or event heat for traffic.

Recommended visible style when using a secondary tag:

`【违规要素】③煽动对立·借机引流 / ④攻击高校与制度（言语激烈、上纲上线）　—　补充：网暴动员与群体围攻；号召网民围攻学校账号。`

The script generates the evaluation box directly from Excel fields and extracted page/screenshot text using conservative keyword rules. This is a final-document convenience, not a verified legal conclusion. For sensitive or ambiguous cases, review `处理日志.csv` and revise the generated note manually.

