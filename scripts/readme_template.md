# 车间排产：精确求解、禁忌搜索，和停机后的重排

个人学习项目，用 AI 编程工具完成。算例是公开的标准算例，不是真实工厂的数据。

做了什么：把一批活排到几台机器上，让最后一道工序尽早做完。用整数规划和约束规划求最优方案，再写派工规则和禁忌搜索作比较，并比较机器停了、来了急单之后的几种重排办法。

得到什么：{all_n} 个公开算例里，约束规划证明了 {all_proven_cp} 个的最优值，全部和公布值一致。禁忌搜索在 {j[instances]} 个作业车间算例上平均比公布最优值长 {j[tabu_gap]}%，对照的派工规则一共试了 {j[rules_tried]} 种排法，每个算例挑最好的一种，平均长 {j[rule_gap]}%。机器停了或来了急单，重排比只往后推平均早 {o[free_vs_shift][abs]}% 做完，比每次都挑最好的简单做法早 {o[free_vs_simple][abs]}%；被改动的工序，平均可以比只往后推还少。

最大的局限：标准算例没有换型时间、人员班次、物料等待，也没有真实的停机记录，所以这里的百分比不能直接当成工厂里能省下的时间。

**[打开网页](https://luoaini1213.github.io/job-shop-scheduling/)**（下载后双击 `docs/index.html` 也能开）：可以看每个算例的甘特图和关键路径，也可以点「机器 3 停 2 小时」看重排前后。不用联网。

![网页截图](docs/img/page.png)

## 问题是什么

- 一批作业，每个作业有几道工序，必须按顺序做。
- 每道工序占用一台机器一段时间，中途不停。一台机器同一时刻只能做一道工序。
- 作业车间：每道工序的机器是指定的。柔性作业车间：一道工序有几台机器可选，用时可能不同。
- 要定的是：每台机器上谁先谁后（柔性的还要定去哪台机器）。目标是完工时间，也就是最后一道工序做完的时刻，越早越好。

难在先后次序的组合太多：10 个作业、10 台机器，每台机器上有 10 个作业的全排列，10 台机器相乘。

## 用了哪些方法

**派工规则**。轮到安排下一道活时，按一个简单的数从等着的工序里挑一道。例如 SPT 挑用时最短的，MWKR 挑所属作业剩余工作量最多的。算得快，但只看眼前。

对照不能太弱，所以试了 14 种规则。每种规则又有几种排法：一种是挑出工序后马上开工；一种叫活动排程，允许机器稍等一下更急的活，但不能等到足够塞进另一道工序那么久；柔性作业车间还多一种，由先空出来的机器自己挑活。作业车间一共 {j[rules_tried]} 种排法，柔性 {m[rules_tried]} 种，每个算例取最好的一种作对照。各种搜索的起点只用五种基本规则（SPT、LPT、MWKR、LWKR、FIFO）里最好的。

**整数规划**（`src/jobshop/mip.py`）。每道工序的开始时间是一个变量；同一台机器上的每两道工序有一个 0 或 1 的变量，表示谁先谁后。「甲先或乙先」不是线性的，要靠一个很大的常数 M 把它拆成两行不等式，变量取 1 时第一行起作用，取 0 时第二行起作用。

M 怎么取：够用就行，不要贪大。这里取「甲最晚什么时候必须做完」减「乙最早什么时候能开始」，两个时刻都由作业自己的前后工序和一个已知方案的完工时间推出来。M 太大道理上也不会算错，但求解器允许 0 或 1 的变量有极小的误差，这点误差乘上很大的 M，就可能放过一点重叠，所以太大也有风险。小一些还有另一个好处：求解器先解的是允许 0.01、0.5 这种小数的松弛问题，M 很大时先后变量取一个小数就能让两行都不起作用，松弛问题说明不了什么，只能靠不断分支去试。

另外加了一条容易想到的约束：完工时间不会小于任何一台机器上全部工作的总和（再加上最短的前置和后续时间）。

**约束规划**（`src/jobshop/cp.py`，OR-Tools CP-SAT）。每道工序是一段时间区间，直接告诉求解器「这台机器上的区间不能重叠」，不需要大 M。求解器不断缩小每道工序可能的开始时间，并从走不通的分支里学到新的限制。

**禁忌搜索**（`src/jobshop/tabu.py`）。从最好的派工方案出发，每一步在附近的方案里选一个最好的走过去，哪怕它比现在差；刚改过的次序一段时间内不许改回来，免得来回打转。

只动关键路径上的工序，理由是：完工时间就是关键路径的长度，改动如果没有碰到这条路径，它还在那里，完工时间不可能变短。同一台机器上连着的一串关键工序叫一个块，块中间两道工序对调，块的头尾和总长都没变，也没有用，所以值得动的只有块的头和尾。N5 邻域只对调每个块头两道和末两道；N7 还允许把块里的工序挪到头或尾。两种都写了，在 ORB01 到 ORB10 上比较后选了 {tj[neighbourhood]}，禁忌长度 {tj[tenure]}，{tj[stall]} 步没有进步就回到最好的方案再打乱一点。柔性作业车间每步取出一道关键工序，放到任意一台能做它的机器的合适位置。

## 结果

评价办法和「什么算失败」在跑正式算例之前写进了 [docs/design.md](docs/design.md)。每个算例的数字在 [docs/results.md](docs/results.md)。

### 完工时间

| | 作业车间（FT、LA） | 柔性（MK01 到 MK10） |
|---|---|---|
| 算例数 | {j[instances]} | {m[instances]} |
| 约束规划证明最优 | {j[cp_proven]} | {m[cp_proven]} |
| 整数规划（HiGHS，{c[highs_seconds]} 秒）证明最优 | {j[highs_proven]} | {m[highs_proven]} |
| 派工规则，所有排法里每题取最好，比公布最好值平均长 | {j[rule_gap]}% | {m[rule_gap]}% |
| 禁忌搜索，5 个种子平均 | {j[tabu_gap]}% | {m[tabu_gap]}% |
| 禁忌搜索，每个算例取最好的种子 | {j[tabu_gap_best_seed]}% | {m[tabu_gap_best_seed]}% |
| 禁忌搜索，每个算例取最差的种子 | {j[tabu_gap_worst_seed]}% | {m[tabu_gap_worst_seed]}% |
| 禁忌搜索平均比上面的规则短 | {j[tabu_below_rule_percent]}% | {m[tabu_below_rule_percent]}% |
| 至少一个种子达到公布最好值 | {j[tabu_reaches_published_in_some_seed]} | {m[tabu_reaches_published_in_some_seed]} |

补充：

- 只用五种基本规则、每题取最好，平均长 {j[basic_rule_gap]}% 和 {m[basic_rule_gap]}%，禁忌搜索比它短 {j[tabu_below_basic_rule_percent]}% 和 {m[tabu_below_basic_rule_percent]}%。这个对照偏弱：单独一条 SPT/TWKR（用时除以作业剩余工作，小的先做）在作业车间上就是 {spt_twkr}%。
- 规则再加随机扰动，每题跑 {c[random_rule_runs]} 次，和上面所有排法一起取最好，平均长 {j[random_gap]}% 和 {m[random_gap]}%，禁忌搜索仍短 {j[tabu_below_random_percent]}% 和 {m[tabu_below_random_percent]}%。
- 有 {j[rule_is_optimal]} 个作业车间算例，规则就已经排到最优，禁忌搜索在这些题上没有可以改进的。
- 约束规划没有证明最优的：作业车间 {j_open}；柔性 {mk_open}。
- 约束规划和 HiGHS 都证明最优的有 {st[proven_by_both]} 个，两者的值全部相同，也都等于公布值。
- 禁忌搜索差距最大的是 {j_worst_name}（{j_worst[0]}%）和 {m_worst_name}（{m_worst[0]}%）。

{copt_text}COPT 的使用协议正文没有随 pip 包提供，对公开性能对比有没有限制没有查清，所以这里不写它的用时，也不拿它和别的求解器比快慢。

### 两个小对照

- 只动关键路径，还是随便动：{js_n} 个 10 × 10 算例，同样走 {c[tabu_iterations][job shop]} 步。只动关键路径比公布值平均长 {cr[critical_only_gap]:.2f}%。随便动是每步在所有不会成环的相邻工序里随机抽 8 对：用同样的估算来挑，平均长 {cr[any_pair_gap]}%；换成把 8 对都重新算准再挑，平均长 {cr[any_pair_exact_gap]}%。随便动也能找到不错的方案，只是同样步数下差一截。
- 大 M 取紧，还是取成全部加工时间之和：6 个小算例，HiGHS 每次 {b[seconds]} 秒，结果没有差别。两种都证明了 {bt[proven]} 个，在证明了的算例上分支节点数都是 {bt[nodes_on_common]}。原因是 HiGHS 会先做预处理，自己把过大的 M 收紧，处理完两种写法变成同一个问题（测试里核对过）。关掉预处理再比，各证明 {bp[proven]} 个和 {bq[proven]} 个，FT06 是取松的节点少，LA01 是取紧的节点少，看不出稳定的差别。
- 真正有用的是「机器总负荷」那条约束。有它，停下时的下界平均离最优值还差 {bt[bound_gap]}%；去掉它，差 {bn[bound_gap]}%。

### 停机和急单

{o[cases]} 个场景：11 个算例，每个 2 次停机、2 次急单，时刻、机器和时长随机（种子固定）。已经开工的工序不能改。表里「改了」的两列，是还没开工的工序里，换了开工时间或机器的、先后次序变了的各占多少。「不用求解器的做法」包括只往后推、保持原次序但能早就早、用各种规则把没开工的重新派一遍、把急单插进空档，停机试了 {o[simple_plans_tried][stop]} 种，急单试了 {o[simple_plans_tried][rush]} 种，每个场景挑完工时间加急单晚交最少的一种。

| 情况 | 做法 | 完工时间比原计划晚 | 改了开工时间或机器 | 改了先后次序 | 急单按时 |
|---|---|---|---|---|---|
{replan_rows}

- 全部重排的完工时间平均比只往后推少 {o[free_vs_shift][abs]}%（停机 {stop[makespan_vs_shift_percent]:.2f}%，急单 {rush[makespan_vs_shift_percent]:.2f}%）：{o[cases]} 个场景里 {o[free_vs_shift][earlier]} 个更早，{o[free_vs_shift][same]} 个一样，{o[free_vs_shift][later]} 个更晚。
- 和每次都挑最好的简单做法比，优势缩小到 {o[free_vs_simple][abs]}%（停机 {stop[makespan_vs_simple_percent]:.2f}%，急单 {rush[makespan_vs_simple_percent]:.2f}%）：{o[free_vs_simple][earlier]} 个更早，{o[free_vs_simple][same]} 个一样，{o[free_vs_simple][later]} 个更晚。
- 只往后推看起来最省事，其实也不少改：先后次序没变，但后面的工序一路顺延，平均有 {o[changed_shift]} 道工序的开工时间变了。全部重排是 {o[changed_0]} 道，最好的简单做法是 {o[changed_simple]} 道。
- 每改一道算 1 个时间单位的损失，改动降到 {o[changed_1]} 道，比全部重排少 {o[fewer_changes_than_free_1]}%；完工时间平均比全部重排多 {o[price1_vs_free][percent]}%，最多的一个场景多 {o[price1_vs_free][largest_percent]}%。算 5 个单位，改动 {o[changed_5]} 道，完工时间平均多 {o[price5_vs_free][percent]}%。
- 先保完工时间、再少改动：{o[cases]} 个场景的完工时间都和全部重排一样早，改动 {o[changed_tie]} 道，比全部重排少 {o[fewer_changes_than_free_tie]}%，平均也比只往后推的 {o[changed_shift]} 道少（{o[tie_changes_versus_shift][fewer]} 个场景更少，{o[tie_changes_versus_shift][same]} 个一样，{o[tie_changes_versus_shift][more]} 个更多）。这种做法是看过前面的结果之后才加的。
- 罚的是换开工时间和换机器，不罚先后次序，所以先后次序改得并不少。
- 四种重排一共求解 {o[solved]} 次，{o[unproven_total]} 次没有在限定步数内证明最优。全部重排的 {o[cases]} 次都证明了。先保完工时间那种没证明的有 {o[unproven_tie]} 次，它们的完工时间已经和证明过最优的全部重排一样早，没证明的只是改动能不能更少。罚固定损失的两种没证明的有 {o[unproven_priced]} 次，没证明的是完工时间和改动合在一起的那个数。

### 看重交货期的时候

每个作业有交货期和重要程度，目标换成加权拖期（晚交多少乘重要程度，加起来）。{w[cases]} 个算例，交货期是总加工时间的 1.3 倍或 1.5 倍。

| 全部算例的拖期总和 | 1.3 倍 | 1.5 倍 | 合计 |
|---|---|---|---|
| 公布值 | {w13[published]} | {w15[published]} | {wa[published]} |
| 派工规则，{w[rules_tried]} 种排法里每题取最好 | {w13[rule_value]} | {w15[rule_value]} | {wa[rule_value]} |
| 其中只用八种基本规则 | {w13[basic_rule_value]} | {w15[basic_rule_value]} | {wa[basic_rule_value]} |
| 禁忌搜索，5 个种子平均 | {w13[tabu_mean]} | {w15[tabu_mean]} | {wa[tabu_mean]} |
| 约束规划 | {w13[cp]} | {w15[cp]} | {wa[cp]} |

约束规划在 {w[cp_matches_published]} 个算例上都得到和公布值一样的结果，其中证明了 {w[cp_proven]} 个。禁忌搜索的总和比最好的规则少 {wa[tabu_below_rule_percent]}%，但比公布值高 {wa[tabu_above_published_percent]}%；交货期紧的时候差得多（{w13[tabu_above_published_percent]}%），松的时候差得少（{w15[tabu_above_published_percent]}%）。

另外在 6 个小算例上用 HiGHS 核对过这个目标：{c[highs_seconds]} 秒里只证明了 {w[small_both_proven]} 个，值和约束规划相同。

## 不好的结果和局限

- 禁忌搜索在柔性算例上明显不如在作业车间上：平均差 {m[tabu_gap]}%，{m_worst_name} 差 {m_worst[0]}%。它每一步要把关键工序逐个取出来重算，慢得多，所以事先只给了 {c[tabu_iterations][flexible]} 步，作业车间是 {c[tabu_iterations][job shop]} 步。
- 约束规划也有做不出来的：{j_open} 和 {mk_open} 在限定的步数内没有证明最优。MK10 上它的方案是 {mk10_cp}，禁忌搜索最好的种子是 {mk10_tabu}，公布的最好值是 {mk10_pub}，两种方法都还差一截。
- 看重交货期时，禁忌搜索做得不够好：合计比公布值高 {wa[tabu_above_published_percent]}%。它每一步要把候选方案逐个完整重算，步数只有完工时间版本的四分之一。
- 整数规划只证明了 {all_proven_highs} 个。10 个作业、10 台机器以上的作业车间算例，在 {c[highs_seconds]} 秒里一个都没有证明。
- 有 {j[highs_bound_is_optimal]} 个作业车间算例，HiGHS 停下时的下界已经等于最优值。但其中 {j[of_these_by_load_row]} 个，这个下界就是我们自己加的「机器总负荷」约束直接给出的，不是求解器分支算出来的，靠分支得来的只有 {by_branching} 个。这些算例里多数缺的是找到一个那么好的方案。
- 本来以为大 M 取紧会让整数规划快不少，实际没有看到，原因见上面的小对照。
- 惩罚改动没有达到事先定的要求。要求是改动少 20% 以上，而且完工时间多出不到 1%；每改一道算 1 个单位时，完工时间平均多了 {o[price1_vs_free][percent]}%。原因是 1 个单位对 MK 算例太重，它们的完工时间只有几十到两百。固定的损失不能照搬到不同的车间。
- 规则对照原来只用五种基本规则，偏弱，现在换成了更强的一组，禁忌搜索的优势从 {j[tabu_below_basic_rule_percent]}% 降到 {j[tabu_below_rule_percent]}%。
- 设计文档里定了七条失败标准，{failed_text}，其余没有触发。

- 标准算例只有工序、机器和用时。没有换型、班次、物料、运输和返工。
- 停机的长短是假设一开始就知道的，真实情况里往往边修边改。
- 每种重排情况在每个算例上只有 2 个场景，平均数受个别场景影响大。
- HiGHS 按秒限时，机器慢一些，或者同时有别的任务在跑，证明最优的个数会变少。
- 约束规划和 HiGHS 用的是两种不同的模型，这里不是求解器之间的公平比赛。

## 怎么知道没有算错

- 所有方案（{chk[schedules]} 份）都过一个单独写的检查程序 `src/jobshop/check.py`，不合格的 {chk[with_violations]} 份。它不引用任何求解代码，自己读原始数据，检查每道工序做了一次、机器选对、用时对、先后对、不重叠、停机时没有在做、已经开工的没有被改，并重算完工时间和拖期。
- 极小的随机算例用枚举算出真正的最优值，和整数规划、约束规划、禁忌搜索、重排逐一核对。
- 证明最优的值和两处公布的数据核对。
- 另一个 AI 助手做过一次独立核对，用另写的代码重算了方案和主表。它发现「随便动」那个对照的筛选条件写反了，当时得到的 9.3% 作废，上面已经是改正后的数；也指出了规则对照偏弱、换机器没有算进改动。改了什么记在 [docs/design.md](docs/design.md) 最后一节。
- 故意改坏代码 {mu[total]} 处，测试抓住了 {mu[caught]} 处（`results/mutation.json`）。前后一共漏过六处：其中五处补了测试，另一处改了等于没改，换成了别的改法。
- {rr_date} 用一条命令从头重算了一遍：{rr[items]} 项里 {rr[identical]} 项完全相同；{rr[same_proven_value]} 项是按秒限时的，两次都证明最优，值相同；{rr[stopped_by_clock]} 项是按秒停下、没有证明最优的，不作比较；不同的 {rr[different]} 项。

## 怎么运行

```bash
python -m pip install -r requirements.txt          # Python 3.11 或更新
python -m pytest                                   # 测试
python scripts/run_experiments.py                  # 补齐缺少的结果，可以随时停，再运行会接着算
python scripts/summarize.py && python scripts/build_readme.py && python scripts/build_page.py
python scripts/reproduce.py                        # 从头重算并比对，要几个小时
python src/jobshop/check.py results/schedules      # 检查全部方案
python -m pip install -r requirements-copt.txt     # 可选：COPT 核对，没有许可时有规模限制
```

运行环境：{e[processor]}，{e[threads]} 线程；{e[system]}；Python {e[python]}；highspy {e[highspy]}，ortools {e[ortools]}，{copt_version}。求解器最多用 {c[threads]} 个线程。{note}

| 文件 | 内容 |
|---|---|
| `src/jobshop/instance.py` | 读算例 |
| `src/jobshop/rules.py` | 派工规则 |
| `src/jobshop/mip.py` | 整数规划，交给 HiGHS 或 COPT |
| `src/jobshop/cp.py` | 约束规划 |
| `src/jobshop/graph.py` | 关键路径 |
| `src/jobshop/tabu.py` | 禁忌搜索 |
| `src/jobshop/reschedule.py` | 停机和急单 |
| `src/jobshop/check.py` | 单独的检查程序 |

## 数据来源和许可

FT、LA、ORB 来自 [OR-Library](https://people.brunel.ac.uk/~mastjjb/jeb/orlib/legal.html)，MK 来自 [SchedulingLab/fjsp-instances](https://github.com/SchedulingLab/fjsp-instances)，都是 MIT 许可，原文件和许可在 `data/` 里。公布的最优值和上下界、每个网址和查看日期见 [docs/sources.md](docs/sources.md)。COPT 是 Cardinal Operations 的产品，本仓不包含它的任何文件。本仓代码用 MIT 许可。

## English summary

A personal learning project, built with AI coding tools, on public benchmark instances (no real factory data).

- **Built**: a disjunctive integer programme (HiGHS, optional COPT cross-check), a CP-SAT model, dispatching rules and a tabu search on the critical path for the job shop (FT, LA) and the flexible job shop (Brandimarte MK01 to MK10); re-planning after a machine stop or a rush order; weighted tardiness as a second objective; a stand-alone feasibility checker; a static page with Gantt charts.
- **Found**: CP-SAT proved the optimum on {all_proven_cp} of {all_n} instances, all equal to the published values. The tabu search is on average {j[tabu_gap]}% above the published optimum on the {j[instances]} job shop instances and {m[tabu_gap]}% above the best published value on the {m[instances]} flexible ones; the best of {j[rules_tried]} and {m[rules_tried]} dispatching variants per instance is {j[rule_gap]}% and {m[rule_gap]}% above. Over {o[cases]} random disruptions, full re-planning finishes on average {o[free_vs_shift][abs]}% earlier than only pushing work back and {o[free_vs_simple][abs]}% earlier than the best solver-free repair; charging one time unit per changed operation finishes on average {o[price1_vs_free][percent]}% later than full re-planning (at most {o[price1_vs_free][largest_percent]}%) and changes {o[fewer_changes_than_free_1]}% fewer operations, which misses the 1% limit set beforehand; asking for the earliest finish first and the fewest changes second (added after seeing the first results) finishes just as early with {o[fewer_changes_than_free_tie]}% fewer changed operations. For weighted tardiness CP-SAT matches the published values on all {w[cases]} cases, while the tabu search is {wa[tabu_above_published_percent]}% above them in total.
- **Limits**: benchmark instances have no set-up times, shifts or material delays; stop lengths are assumed known at once; two disruptions of each kind per instance. {copt_english}; no speed comparison with it is made, because the terms on publishing such comparisons could not be confirmed.
