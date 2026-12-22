# SHA citation map (RM-501)

Generated 2026-10-03 from `.git/filter-repo/commit-map` by the RM-501 slice. This is the RULE-SAFE repair for the APPEND-ONLY history files: their bodies are NOT edited (`feedback_no_history_rewrite`; `docs/claude-md-history.md` is a verbatim snapshot that must never be edited). Look a dead citation up here instead.

Method: a token is listed only if it (1) does NOT resolve as a commit at HEAD (`git cat-file --batch-check`), and (2) is an UNAMBIGUOUS prefix of exactly one old sha in the commit-map, whose new sha is not forty zeros and DOES resolve at HEAD. Live citations are never listed, so a coincidental old-prefix match on a live sha cannot mislead. Same-length abbreviation of the new sha is given; `git show <new>` works.

Living docs were repaired IN PLACE instead, by `tools/rewrite_sha_citations.py --skip-resolvable . --apply` (see the RM-501 commit).

Counts per file (distinct dead-but-mapped tokens):

- `docs/LEDGER.md`: 312
- `docs/history_notes.md`: 295
- `docs/ROADMAP_HISTORY.md`: 131
- `docs/ORCHESTRATION_FINDINGS_ARCHIVE.md`: 88
- `docs/claude-md-history.md`: 2
- `docs/qa/PGR_QA_2026-07-04.md`: 1
- union: 349

Tokens absent from the commit-map are NOT listed: many are not commit ids at all (digests, game ids), and the rest predate or escaped the 2026-06-21 rewrite. Do not read their absence here as a loss.

## Map (dead -> live)

| dead | live | cited in |
|---|---|---|
| `0139f798` | `85907dc0` | LH |
| `0357defb` | `d679d09e` | LH |
| `0464e84d` | `951f920a` | L |
| `04dbc6a4` | `44d1538d` | LH |
| `04e1a391` | `c388b705` | H |
| `0522ceab` | `09521bce` | LHR |
| `0762d1cb` | `46da4349` | L |
| `08ec3ebd` | `284816f2` | LHR |
| `09184ff3` | `3be3c47b` | LH |
| `0a70a547` | `e2c7215c` | LH |
| `0b2eea62` | `16d75502` | LHRO |
| `0c2b88e5` | `861c56fe` | LHRO |
| `0f19a147` | `4688169a` | LH |
| `0f32dd81` | `539947a9` | LO |
| `0fa8f83e` | `5417e653` | LH |
| `1011f47d` | `a211a58e` | LHR |
| `13151b30` | `3274fa60` | LH |
| `138d4740` | `fa70082f` | LH |
| `139ef216` | `9e0c0302` | LHO |
| `141c1333` | `1e877692` | LHRO |
| `14f3c268` | `8a998f06` | L |
| `160de74e` | `23ad5841` | LH |
| `183f1969` | `ffedbd2b` | LHR |
| `186a9165` | `a6b198db` | LH |
| `19451ce9` | `bc44148b` | LH |
| `19f66829` | `2cf26900` | LRO |
| `19f8116f` | `eff7ca7c` | LHR |
| `1a96b764` | `6f005221` | LHR |
| `1cdbc716` | `b3742f28` | LHR |
| `1d116194` | `7c3eb63f` | LRO |
| `1d7da921` | `03da3fe1` | LRO |
| `1f4f4118` | `b9cb0092` | LRO |
| `1f702711` | `374fc56e` | LRO |
| `1f7dbe62` | `a893194b` | LHRO |
| `20d9f395` | `ef497dab` | LRO |
| `21aca86e` | `0588f259` | LH |
| `22a508e7` | `b125b3c3` | H |
| `22a71c4e` | `b35161fe` | L |
| `22faeb8b` | `9fdbc260` | LHR |
| `2376b4e8` | `03ff4f5c` | LO |
| `240f0d8a` | `1c8a08dc` | H |
| `24375fe7` | `9fa31f81` | LHR |
| `254b8875` | `1ab65e32` | L |
| `262eaef0` | `33b4d225` | LH |
| `274be121` | `b8df0a94` | LH |
| `2784db8f` | `63cd5489` | LHR |
| `27873cc1` | `14bcd188` | LHRO |
| `278d0253` | `7fa62ea1` | LH |
| `27d6e2f2` | `6b49d838` | LH |
| `28a55781` | `2f90ee2e` | H |
| `29cd2788` | `3d4d3b38` | LRO |
| `29fa1750` | `9db9cf93` | L |
| `2a839bfe` | `033175b8` | H |
| `2d347dc0` | `e498b756` | LHR |
| `2d49b35b` | `fddb6f1e` | L |
| `2e5326b5` | `7433e8fb` | LH |
| `307273f8` | `786fb354` | LH |
| `3263dc40` | `485719d6` | LHR |
| `33dc9b3a` | `428b7243` | LHRO |
| `34d3b749` | `433fd35f` | LH |
| `3581afed` | `02f61514` | LRO |
| `359a131a` | `2dd4dfd1` | LH |
| `386d5e2c` | `5a816be2` | L |
| `391191be` | `b1e59807` | LHR |
| `39303acb` | `45b09c5c` | LHR |
| `3a129071` | `4635b71b` | LRO |
| `3b468861` | `1f30c0e9` | L |
| `3b6679fb` | `76f4d629` | LH |
| `3bd5668f` | `9a50b8f4` | LH |
| `3c123060` | `18f37d4f` | LRO |
| `3f4dc43f` | `fdbbeaa3` | LH |
| `401ec592` | `a0ad9ed0` | LH |
| `41750fa1` | `4d70ef43` | O |
| `4202760c` | `48d88763` | HO |
| `43acb128` | `8c805991` | LH |
| `44174fb1` | `3a4ad5df` | LH |
| `4623edd7` | `5db73817` | LH |
| `47739bd6` | `870a015e` | LH |
| `47b9e5d6` | `8ab15fa6` | LHR |
| `483e9567` | `8abc6472` | LH |
| `48fcee51` | `16adb6cb` | LH |
| `4916d8e4` | `8e69b120` | O |
| `49da557a` | `1b4b7445` | O |
| `4a9b820f` | `4b2f4a17` | H |
| `4b15b031` | `bfe69c11` | LHRO |
| `4b1804da` | `46ed2999` | LHRO |
| `4be96220` | `47d8511e` | LHR |
| `4c3a3c2d` | `8423e711` | LHR |
| `4d09f8ac` | `f621168d` | LHRO |
| `4d20ef17` | `89e05faf` | LHR |
| `4d5d54f0` | `1822e22f` | LHR |
| `4da01fbe` | `35e0119d` | LHR |
| `51b9e957` | `3b2764bb` | LH |
| `52c63336` | `2f7558ae` | H |
| `541cd9d3` | `a685a530` | LHROC |
| `5445502e` | `0c464f6c` | LRO |
| `544cff59` | `7bb5a1b3` | LHRO |
| `56052df9` | `a98c9c26` | LH |
| `5627053b` | `05554acb` | LRO |
| `5669d682` | `aa38bde4` | LH |
| `597ffc95` | `ff10d1e4` | LHRO |
| `5a9a689a` | `5972135a` | L |
| `5c24814b` | `6a771d61` | H |
| `5e74ed48` | `ad420aff` | LH |
| `5e9f1865` | `d47d6ccd` | LHR |
| `5f3391c8` | `ff35b227` | L |
| `60c3d6f7` | `d7e34e1d` | H |
| `6273d655` | `ca11fb08` | LH |
| `63486e8a` | `4e5feb20` | LH |
| `6350c6d1` | `f45b55a1` | L |
| `637633c6` | `35cdbd1c` | LHR |
| `64591d5f` | `eb361c27` | LH |
| `647b455e` | `6484bc56` | LRO |
| `65164b98` | `2b5a0aa3` | LH |
| `6585b77a` | `9435024c` | LH |
| `6673e619` | `60f9299f` | LHR |
| `67340b84` | `c7286852` | L |
| `6767fd18` | `588e6ccc` | LO |
| `67a02980` | `643d4899` | H |
| `67fe203d` | `9ff93ac4` | LH |
| `68b6cc54` | `a7714376` | LH |
| `68eb01bc` | `e1559269` | LHR |
| `69cb9dde` | `ba3e7ef8` | LH |
| `69f9085d` | `94b16a4a` | LHRO |
| `6a2e5f8c` | `67563293` | H |
| `6c5104c7` | `84266e5f` | LHR |
| `6d3d7e03` | `938616f3` | LH |
| `6e8989ec` | `c410ed2c` | LH |
| `6ee56952` | `8afd6409` | LH |
| `6f7a5756` | `06c310cb` | LHRO |
| `700fa6a8` | `3abe9e89` | LHRO |
| `7015e566` | `dcbc8299` | LH |
| `718b4a27` | `a553a38b` | LHR |
| `72509d5c` | `e0222fcd` | LHR |
| `72cd1681` | `0c75a469` | LH |
| `72e5bf0d` | `bfca35b3` | O |
| `73e221a4` | `8040ba80` | LH |
| `7417a7a8` | `b319bbed` | LHRO |
| `74ba5d31` | `75befdd8` | LHR |
| `74cca91d` | `c92a0da0` | LH |
| `74e3b659` | `89b6160d` | LH |
| `74e9cf1b` | `f46f73d5` | LR |
| `75a2c10b` | `8ef51ffb` | LH |
| `76691def` | `38b8b0ef` | LO |
| `77b4d7f7` | `8610b835` | L |
| `77e5ed20` | `577546fb` | H |
| `77ef5e2a` | `ed4175b5` | LHR |
| `790b0236` | `e5fffddc` | LHRO |
| `7b2224e5` | `99ad3048` | LH |
| `7b96328f` | `a577a6cd` | LHRO |
| `7c22e3bb` | `1273fc76` | LHO |
| `7c695a69` | `ba6ca16d` | LH |
| `7c820bfd` | `4e8b132f` | LO |
| `7de74b2c` | `ec7f3695` | LHR |
| `7e1ef864` | `4a0d1f2e` | LH |
| `7e803410` | `1579129f` | LH |
| `806c77dd` | `b69f8112` | LH |
| `8113030a` | `b614c77c` | LH |
| `8116c6c2` | `e50bf8b3` | LHRO |
| `81f74d88` | `30e2d3fa` | LH |
| `85065ff6` | `15cd15c1` | LHR |
| `85b13b7c` | `693f51de` | LHRO |
| `85c54ba3` | `1f3f03db` | LHRO |
| `85d6b29e` | `177744ae` | LHR |
| `869656a0` | `b873d600` | LHRO |
| `876e8440` | `6e973717` | LHR |
| `87f41baf` | `7f9b274c` | LHR |
| `89934b80` | `1cd0a8e9` | LH |
| `8b6953f5` | `2aed1857` | L |
| `8c3a6ad6` | `63443bd3` | LH |
| `8c63b79b` | `afc5ae8f` | LH |
| `8c7319f5` | `daa5e93f` | LH |
| `8ccbaa9c` | `eacbd9e6` | LHR |
| `917cbb89` | `035d7ff7` | LH |
| `91b6b847` | `66da8141` | LHRC |
| `91cf480a` | `68fcb6dd` | LH |
| `92ca2279` | `df4a2b0c` | LHR |
| `93f76c53` | `82985cb9` | H |
| `94b31bad` | `108a70d4` | LHR |
| `9564e36d` | `352a6772` | H |
| `96cf5241` | `b32c1d12` | LHRO |
| `978490e3` | `77a5ae76` | LHR |
| `97920f56` | `19a8ae52` | LHRO |
| `97d781ec` | `06a34374` | LHR |
| `9845586f` | `308062bf` | H |
| `98816b05` | `f7648339` | H |
| `98c04ea4` | `0056ea6a` | LH |
| `9a2e9a5f` | `0aee3970` | LH |
| `9b55615d` | `a4b7275e` | LHO |
| `9cc5a6ad` | `a0b07301` | LH |
| `9ccc64fa` | `3d28fd46` | LHO |
| `9cd3336d` | `ef81881b` | LH |
| `9d892ed8` | `74ab6dda` | LHR |
| `9da9358a` | `b03a5492` | LHRO |
| `9e56d23d` | `83e147cf` | LHO |
| `9e90c28d` | `778b9ff5` | LH |
| `9f7ecff5` | `296ebf37` | H |
| `a13d7496` | `ed90ab83` | LHR |
| `a18a75d3` | `621bf0b8` | L |
| `a2c45e71` | `dc838736` | L |
| `a30cbba4` | `ccfd2e18` | LHO |
| `a31ef769` | `65a969fb` | LH |
| `a459b737` | `16634fad` | LH |
| `a4d6e6ba` | `ea508473` | LHR |
| `a4db6aab` | `e8117ec6` | LH |
| `a5101e20` | `07cb6365` | LH |
| `a5d266b3` | `be063521` | L |
| `a61703ef` | `4d076ed4` | LHR |
| `a63c0d47` | `2b7b5820` | LHRO |
| `a6c4d384` | `9c1d0bef` | LH |
| `a78fe657` | `c47fbfb3` | H |
| `a7c59635` | `b993f73d` | H |
| `a8158629` | `183d0aed` | LHRO |
| `a93404ec` | `9f23a16e` | LH |
| `aa5f9756` | `f300e373` | LH |
| `aa6f670d` | `02223183` | LH |
| `aa8336ad` | `93106638` | LH |
| `aab53e37` | `7ddada96` | LHRO |
| `ab23c32c` | `53fba7e4` | LHO |
| `ab54c64a` | `93bb1eea` | LHR |
| `ac404c13` | `aa108943` | LHRO |
| `ad4c9906` | `8150670d` | LHR |
| `ada17002` | `070d3833` | LHR |
| `ae09ab27` | `6f626471` | LHR |
| `ae47d0eb` | `75877e32` | LHR |
| `aeb7f1d2` | `e16e2b8f` | LH |
| `af04914f` | `242d1caf` | LH |
| `af46008c` | `a39990fb` | LH |
| `afa07330` | `a2cd9fdc` | LH |
| `b09c100d` | `c834b03c` | LH |
| `b17531e1` | `9d22cda8` | LH |
| `b1f27bb1` | `d6d1e7ee` | LH |
| `b234ce8d` | `5c805820` | LH |
| `b2953489` | `57809f53` | H |
| `b54d040e` | `974a7192` | LHRO |
| `b5533f85` | `5c0a5443` | LHO |
| `b558b12b` | `70fba39b` | H |
| `b58a1550` | `440d8eb7` | LHR |
| `b644709f` | `6cf41667` | H |
| `b83006c3` | `7bd7d6a3` | LH |
| `b896e761` | `17b723bf` | LH |
| `b8bce946` | `641e2952` | L |
| `b8c0695b` | `c2dc40d3` | LH |
| `b96f17e1` | `cbf91d04` | LHRO |
| `ba3d3ea1` | `67c10a0a` | LHO |
| `bbc8e31e` | `66a63857` | LH |
| `bc8c94d3` | `8432c176` | LHRO |
| `be8a033e` | `7dbf75af` | LHR |
| `bfc44e0a` | `81371403` | LH |
| `c07db0ab` | `d853c968` | H |
| `c0c46410` | `26114c6d` | LH |
| `c0d7876b` | `7b8ad84b` | LH |
| `c162e5bd` | `b9c926d0` | LHROQ |
| `c1a13b2d` | `b1bb8669` | LH |
| `c1fde16e` | `cf309592` | LO |
| `c258c4ab` | `54d0706a` | LHR |
| `c47e2891` | `c7396a19` | L |
| `c53480fa` | `a3b6789a` | L |
| `c55f47da` | `5012fab8` | LH |
| `c5cf8b56` | `6e41f277` | H |
| `c5fe019d` | `e28bf733` | LHRO |
| `c7922951` | `9aa4ad3d` | LHO |
| `c9448a29` | `0a604ce8` | L |
| `c9735f6b` | `0d620058` | LH |
| `c97f5fcc` | `ae15e5ca` | LH |
| `c9f53543` | `4bec22b5` | LH |
| `cac1df3a` | `bc4625d8` | LH |
| `cad49029` | `0a1fc4ab` | LHO |
| `cc35d5ed` | `d7f2ff26` | LHR |
| `cdb4af12` | `c1abf144` | H |
| `cdd494fa` | `3c8b4041` | LH |
| `ce33870a` | `6be981ee` | LH |
| `cfdc9f22` | `70b58209` | LHR |
| `d050523b` | `29703759` | LH |
| `d16200b3` | `f20f4419` | LHR |
| `d1f60664` | `e6a78549` | H |
| `d2170d4d` | `bb22cff4` | LH |
| `d2442898` | `4ffb0ea3` | LH |
| `d3cf9643` | `584ce2f4` | LHR |
| `d446ea80` | `ea38b844` | LHRO |
| `d52c984e` | `60df8c43` | LO |
| `d53ae8bb` | `0810c8b4` | LH |
| `d57ca90a` | `381e2e73` | L |
| `d5868799` | `3ed5207c` | LHR |
| `d61330b9` | `ae855950` | LH |
| `d657c1f6` | `d06980e3` | LH |
| `d68cddd3` | `90592c3b` | LRO |
| `d7f5e527` | `2d1ebae3` | LH |
| `d8f7f93c` | `3d35fa8e` | LH |
| `d8ff8d6f` | `ad85f376` | LH |
| `d90badb5` | `2ef2dd4a` | LH |
| `d9347d62` | `8bcc2c5d` | LO |
| `d9580d21` | `d45ad234` | H |
| `da5c0f9a` | `c4fde749` | LO |
| `db6f77d4` | `adda7823` | LHR |
| `db7952f2` | `054f2125` | LH |
| `dbbd7a8d` | `c1b6e66d` | LHR |
| `dc2eb0c3` | `7f698ce7` | LHO |
| `dc5e6293` | `fcd5efb9` | LHRO |
| `dd9aae68` | `7216c246` | LHR |
| `df4c8d38` | `8730f33a` | LH |
| `df892688` | `428098d8` | LHR |
| `e00e3309` | `91c5670b` | LH |
| `e0b119fd` | `e7572b14` | LHR |
| `e0f3da12` | `a5f84acd` | LHRO |
| `e1c996d0` | `5469c7b7` | LHRO |
| `e1fc7603` | `12a5adae` | LH |
| `e3124286` | `88fe3da0` | LH |
| `e33892c3` | `744d1223` | LHO |
| `e4cdcf19` | `1221b921` | LH |
| `e6ab8db3` | `3d12452f` | LO |
| `e8a1f90f` | `b7177702` | H |
| `e954c2cc` | `738074e0` | H |
| `e9b1a5d0` | `4f19d305` | LHR |
| `e9f70e7d` | `fdd03c6d` | LHO |
| `ed9c709c` | `17a5d669` | LHRO |
| `edd76db3` | `f1fcf14d` | LO |
| `edd76db35157ad4e8b297a0c8c48ca58acf46572` | `f1fcf14ddf09e1fcb580e3583d7bac5e8195b3a2` | L |
| `ee826cdc` | `22d86630` | LHRO |
| `ee90195d` | `2d221269` | LH |
| `ee9c6b1c` | `43a55e48` | LH |
| `f03dfc25` | `dc290ffb` | LHRO |
| `f05b853d` | `509c7bc9` | LH |
| `f1075c38` | `11b3b19a` | LHRO |
| `f1c59fb8` | `3d4e4a1f` | LH |
| `f2bdb2fa` | `4089f3d2` | LHR |
| `f3563120` | `b072d35f` | LHRO |
| `f40a91de` | `d923283d` | LH |
| `f40f0362` | `8b080c9f` | H |
| `f4b8e0ee` | `33237e4c` | LH |
| `f508046e` | `cf60bc8b` | LH |
| `f570f527` | `03c8d49b` | LH |
| `f62b5bc1` | `29629fd9` | LH |
| `f7a667f9` | `e1ceb2e1` | LHR |
| `f7aed67f` | `78cecb1b` | H |
| `f8dfc53d` | `2dd5f194` | LHR |
| `f9929bbf` | `799713cf` | H |
| `faeaeb4a` | `568bf013` | LHRO |
| `fb0dd83b` | `0c0a643e` | LH |
| `fb558a10` | `b33d5ef6` | LH |
| `fb66722f` | `5090bd7b` | LHR |
| `fbf305e3` | `87d583bc` | LHR |
| `fc438c24` | `aa31b18c` | LHR |
| `fcd05f3d` | `1d69c83a` | LH |
| `fd156f04` | `f8e747e3` | LHR |
| `fd5e6872` | `90234d76` | LHR |
| `fd95801c` | `7a5fd869` | LHR |
| `fe06b957` | `3a4040cb` | LH |
| `ff4d59d1` | `b47d80e5` | LH |

Legend: L = docs/LEDGER.md, H = docs/history_notes.md, R = docs/ROADMAP_HISTORY.md, O = docs/ORCHESTRATION_FINDINGS_ARCHIVE.md, C = docs/claude-md-history.md, Q = docs/qa/PGR_QA_2026-07-04.md.

## S202 partial squash (2026-12-20): 234 local commits -> `3f492fbe60`

Not an RM-501 repair: these commits were never published. The operator ruled in
chat on 2026-12-20 that they land as the one commit `3f492fbe60`
(`docs/rulings/2026-12-20-held-push-partial-squash.md`). Every citation of a
commit in the first table means `3f492fbe60` on the remote. Its message lists all
234 by hash and subject, so `git log --grep=<hash>` finds it in any clone.
The original commit resolves only in RC's own clone, through the local ref
`refs/backup/s202/main-presquash` (never pushed, never deleted). The citing
documents are not edited.

| cited commit | subject |
|---|---|
| `1daffafa44` | fix(runtime-paths): the state-root resolver ignores an environment value that names no folder - RC_STATE_ROOT  |
| `8dbc2d6341` | fix(dashboard-origin): the resolver never raises, and an override no request could use is ignored - core/dashb |
| `445335f9f3` | fix(release-qa): the REL-8 gate's exit code says what happened, and no check passes on a budget it never read  |
| `1ef8845db4` | fix(rc-gep-forward): send and replay never reject or hang, only a header-safe token is used, junk options and  |
| `a375082337` | merge(s201): land lane true-audit - remaining 166 commits up to a757999bac as one tree |
| `b34085b2f6` | fix(tools): S144-Q-530 - the pre-commit gate refuses a commit when git itself fails |
| `f0ff8829a1` | fix(tools): S144-Q-531 - the inbox responder's public check ignores a same-named tag |
| `305f5db952` | fix(tft): S144-R-96 - an XP read that lost its slash splits on the set's own table |
| `42e30efc06` | fix(s144): the loop controller refuses an unusable config by name and reads a BOM one (S144-P-1275) |
| `596f9e1faa` | fix(s144): the loop controller refuses an explicit --config path it cannot read (S144-P-1276) |
| `997dd9c5be` | fix(s144): the loop controller reads a .JSON argv config in any case as the named config (S144-P-1277) |
| `47c6214b30` | fix(s144): the inbox tick reads a BOM roster or agreement file, and a too-deep one reads as unreadable (S144-P |
| `0123eb7af7` | fix(s144): the sibling-name sweep reads a BOM per-host config, and a too-deep one is a FAULT (exit 3) instead  |
| `678d716a87` | fix(s144): the inbox responder runner reads a BOM agreement, roster or loop config, and a too-deep one reads a |
| `288017402b` | fix(s144): the inbox responder runner's state readers treat a too-deep record as unreadable instead of raising |
| `9a21b04f82` | fix(s144): the progress watcher names a too-deep record malformed instead of dying (S144-P-1294) |
| `a54d215643` | fix(s144): the inbox tick skips a too-deep JSONL line or lock file instead of raising (S144-P-1295) |
| `fd604b031e` | fix(s144): the rank baselines tool no longer replaces a file it cannot read (S144-P-1327) |
| `e07d1f68d9` | fix(s144): the rewind catch-up no longer replaces a state file it cannot read (S144-P-1332) |
| `6645af8631` | fix(s144): the death-pattern analyzer and the rubric route survive any catch-up state file (S144-P-1333) |
| `382922130a` | test(s144): two very slow test files share their work, with the same cases and answers (S144-P-1345, S144-P-13 |
| `db724b826e` | test(s144): six slow stop-claim gate test files share one walk per question (S144-P-1347) |
| `bf26715d96` | test(s144): four more slow stop-claim gate test files share one walk per question (S144-P-1347) |
| `69fb310203` | test(s144): six more slow stop-claim gate test files share one walk per question (S144-P-1347) |
| `42912dc3f7` | test(s144): five more slow stop-claim gate test files share one walk per question (S144-P-1347) |
| `fa6a8e6318` | test(s144): the last four slow stop-claim gate test files share one walk per question (S144-P-1347) |
| `25e97a9a0d` | fix(s144): a damaged replay index is rebuilt from the archive folder (S144-P-1358) |
| `cac29f2bb2` | fix(s144): the census picker also names a census that counts over the whole tree (S144-P-1360) |
| `33d4b544da` | fix(s144): a damaged data file no longer fails the champ-select routes (S144-P-1362) |
| `834b72b085` | fix(s144): a --log-file run starts on its own line after a half-written one (S144-P-1378 part) |
| `8cf4d6b609` | fix(s201): the cross-lane census and ratchet reds of the seven-lane landing |
| `0b0d6de999` | fix(escape-layers): the will-change set follows the suite's Chromium 160 |
| `d307a272e3` | fix(s201): the cross-lane failures of the seven-lane landing suite |
| `cc0de205a3` | fix(s201): the last three reds of the landing suite and the fixture pragmas |
| `f3f33072c8` | chore(s201): landing repair record - lanes ds and true-audit fully on main, orphaned SMB half-edit restored |
| `3e962ad871` | docs: s201 /done - hand-off (SESSION 202), LEDGER 2146, WAKEUP; push held |

The session 202 commits replayed on top, old to new:

| old | new |
|---|---|
| `a22b0bd72b` | `019e5b989e` |
| `19b901bdcc` | `1fca396f52` |
| `b1543dc95d` | `3817dff75e` |
| `44f6a9a0c3` | `c48be4b5c7` |
| `524f15707f` | `42eaec50f6` |
| `002fba76b0` | `b3517ca929` |
| `f335204150` | `79ef80c3f0` |
| `781ed280ef` | `4adcb026bd` |
| `07940bcfa7` | `ea322d288f` |
| `64e836e16a` | `b82204c2a4` |

## S203 partial squash (2026-12-21): 67 local commits -> `6cce6a3907`

Not an RM-501 repair: these commits were never published. The operator ruled in
chat on 2026-12-21 that they land as the one commit `6cce6a3907`
(`docs/rulings/2026-12-21-held-push-pragma-rewrite.md`). Every citation of a
commit in the table means `6cce6a3907` on the remote. Its message lists all 67
by hash and subject, so `git log --grep=<hash>` finds it in any clone. The
original commit resolves only in RC's own clone, through the local ref
`refs/backup/s203/pre-rewrite-main` (never pushed, never deleted). The citing
documents are not edited.

| cited commit | subject |
|---|---|
| `6804d30d21` | fix(keys): RM-827 a key or token file saved with a byte-order mark is read (s203 C19) |
| `c12f4c6c75` | fix(tft): S144-R-243 the live board and coach prompt use the Set 19 names |
| `a47e5580f0` | fix(supervisor): RM-2248 the phase 3 watcher identifies a process before it ends it (s203 C12) |
| `d3e6f4c029` | fix(supervisor): RM-2249 (d) (e) the phase 3 watcher asks the launcher first (s203 C12) |
| `c1401b8c2c` | fix(supervisor): RM-2246 a stale-code kill waits until the new code can start (s203 C12) |
| `228bc7d8f4` | fix(supervisor): the phase 3 watcher leaves a starting supervisor alone for 60 s (s203 C12) |
| `866e01dd25` | docs(ops): the phase 3 watcher's new holds (RM-2246, RM-2248, RM-2249) |
| `a64ca23fff` | fix(tests): RM-2132 nested awaited-future recorder keeps the session's sinks (s203 C18) |
| `d885c8b770` | test(suite): RM-2132 / RM-2250 log each worker's memory per test file (s203 C18) |
| `999d18e507` | fix(suite): RM-2132 --rc-mem-log=auto reaches the xdist workers (s203 C18) |
| `6fd2780360` | fix(stats): S144-R-246 count the games of every operator account in champ select and the lobby |
| `5709bfe74f` | fix(stats): S144-R-246 write no player id to champ_kda.json, count seats stored without an id |
| `7a81082a2d` | feat(tft): read the HUD every second, and OCR only what changed (RM-2244) |
| `49a1c9874f` | fix(tft): S144-R-82 a round store closed on a full queue stops its writer |
| `b4d2e09b08` | fix(tft): S144-R-83 a live rank is no longer stored as the final standing |
| `2299869c3b` | fix(tft): RM-2241 one stored round per combat, with how much of it was seen |
| `354a6fc2b8` | feat(tft): RM-2241 record each TFT round while the game is played |
| `e3856b436e` | refactor(tft): RM-2241 shape the round recorder to the lint census |
| `e4949ff5a9` | fix(tft): RM-2241 the round recorder's loop guards its own body |
| `10e331047c` | test(tft): S144-R-82 the close tests always start from a full queue |
| `6e712c3a8a` | fix(tft): RM-2241 a missed elimination no longer swallows the next round |
| `a67b1742d6` | fix(tft): RM-2241 a hung file read is reported and does not block later games |
| `8bb3fa06be` | test(census): re-measure four pins on the tree with the s203 slices merged |
| `45584f9a30` | docs(backlog): bring the rows up to date with session 203 (s203 C9) |
| `6d48a200bf` | fix(tft): RM-2240 the match-v1 status file lives under the state root (WA9) |
| `b8a04cde66` | test(census): D213 row for core/operator_rows.py, D210 space in a test docstring |
| `b9ad32f0a6` | chore(data): rebuild champ_kda.json without the account id prefix (S144-R-246) |
| `7b8b3dfd06` | docs(archive): s203 tracked copy of the test-suite review note to MAIN (reached 1/1) |
| `d6acac4052` | perf(inbox): S144-R-218 - the reply email check is linear (s203 C25 D) |
| `eb84076eeb` | perf(ds-tests): S144-R-217 - compare the scorer calls before asserting (s203 C25 D) |
| `6622a63408` | perf(tests): share the stop-gate walks in the S144-Q-340 tests (s203 C25 D) |
| `2195d75265` | perf(tests): share the stop-gate walks in the S144-Q-330 tests (s203 C25 D) |
| `c0aea32ddf` | fix(tft): RM-2241 the round store lives under the state root in the packaged app (WA9) |
| `65469674ad` | test(tft): S144-R-82 the close time bound scales with the box and stays below the old wait |
| `8e6422cfea` | chore(fleet): adopt kit v40 (AI name refused before the address, nested tags, needs-operator state, run --help) |
| `6a6e17b100` | perf(tests): the repo walker remembers paths and listings of this checkout (C25-A) |
| `8f4d1fec30` | perf(tests): 256 census files resolve the path of a finding once (C25-A) |
| `6c3b273998` | refactor(tests): 100 production censuses share one is_prod and one held (C25-A) |
| `20d7987a44` | fix(tests): the walker's directory stamps use pathlib (C25-A) |
| `6b62207717` | test: the new walker tests are no census of the tree (C25-A) |
| `700f28d488` | perf(tests): seven whole-tree guards scan once and share only their findings (S144-R-219, C25-B) |
| `81d4f045c4` | test(snapshot): S144-R-223 - 18 build-row browser files stop waiting out the page's own poll (s203 C25) |
| `0e59849877` | test(snapshot): S144-R-224 - the champion-select wrong-type file waits for its answers, not 1 to 1.5 s (s203 C25) |
| `75542d1d86` | test(snapshot): S144-R-223/224 - RepaintClock moves animations and frames too (s203 C25) |
| `2e0ab7b51d` | test(suite): S144-R-220 a run that names files skips the files nobody named (s203 C25 E) |
| `2c219d8531` | docs(tests): guards are chosen with the selector, not by file name (s203 C25 E) |
| `c9affdbfb8` | fix(tools): the guard selector names the guards that judge every test file (s203 C25 E) |
| `a760b38cc5` | docs(backlog): bring the rows up to date with the second half of s203 (C9b) |
| `8b33264042` | fix(tests): two database-leak tests pass on Python 3.12 too (s203 C26) |
| `b8ce51267a` | fix(tests): the OCR cache test runs without pytesseract (s203 C26) |
| `741436ff0f` | fix(tests): the too-deep quota state test holds on Python 3.12 (s203 C26) |
| `291b69b3e7` | refactor(version): one test in the last elif of read_rc_version (s203 C26) |
| `fddc0df6dc` | fix(web): the review's champion name keeps the left edge of its J (s203 C26) |
| `89c0491d67` | fix(tests): the Home retry test waits for the snapshot card (s203 C26) |
| `c2f7f01039` | fix(web): Home keeps its place when text is 2 percent wider (s203 C26) |
| `0d408bebf1` | fix(web): the Home hero line has room at every width (s203 C26) |
| `1d1085c8cc` | fix(tests): live-half digests for home.css and last_match.css (s203 C26) |
| `b2c1fb33d7` | fix(tests): cites and one source check follow main.js (s203 C10) |
| `d453481035` | fix(tests): four test files close the databases they open (s203 C10) |
| `0629a3ac28` | fix(tests): the waiter test's hang guard allows for its heap walks (s203 C10) |
| `5f6cbb34e6` | fix(web): the overlay's BUILD status line takes the overlay's size (s203 C10) |
| `2d1594ee92` | fix(web): a shorter comment keeps overlay.css under its size cap (s203 C10) |
| `b473a80895` | fix(tests): drop a stale opener row; isolate the HTTPError test (s203 C10) |
| `ef91df7600` | fix(tests): the GAP chip test waits for the answer, not the wait card (s203 C10) |
| `abdc8633e8` | fix(tests): nine browser tests wait for the answer, not the wait card (s203 C10) |
| `1af77393bc` | fix(tests): the see-through overlay shot waits for the page's own fades (s203 C10) |
| `477519c4b5` | chore(loop): re-pin the subagent CLI to 2.1.354 (s203 C10) |
