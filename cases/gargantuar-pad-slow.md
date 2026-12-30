# 案例技能：快巨人提前垫小喷的机制与推演启发

[返回目录](../README.md)

面向具备代码计算与分支推演能力的 LLM Agent。基准为 PC 英文 `1.0.0.1051` 原版生存无尽（泳池无尽 PE 验证，规则通用于陆地行）。本文不讲面向人类的经验口诀，直接给出已实机核验的精确机制、可运行 Python 计算器、候选分支启发方案与剪枝约束。

> **核心哲学**：提前垫快巨人是一条**概率型搜索启发（大概率正期望）**，不是确定性规则。它决定「何时值得生成垫小喷分支」；分支是否采纳仍由实际 rollout 读到的新 `Speed()`、全盘约束与后续局面决定。

---

## 1. 核心启发（何时生成「提前垫小喷」候选分支）

- 巨人（`type 23` 白眼 / `type 32` 红眼）出生速度 `s = Speed()` 服从均匀分布 `U(0.23, 0.37)`。
- 触发一次砸击（`state 70`）同时产生两个效果：
  1. **固定硬直**：期间横向位移为 `0`（未减速 **`207 cs`** / 全程减速 **`413 cs`**）；
  2. **无条件重随速度**：退出 `state 70` 时引擎调用 `StartWalkAnim()` → `PickRandomSpeed()`，丢弃旧 `s` 并重新抽取 `S_new ~ U(0.23, 0.37)`。
- **概率收益（大概率拉慢）**：对快巨人（`s > s* ≈ 0.2945`），`P(S_new < s) = (s - 0.23) / 0.14` 显著大于 `0.5`，且期望降速节省的时间随**剩余路程 `D`** 线性放大；对慢巨人（`s < 0.2945`），重随期望加速，超过盈亏平衡距离（`s=0.23..0.26` 仅 `1.30..2.75 格`）时提前垫**平均亏时间**。
- **减速优先于基础速度**：`unchilled s=0.23`（均速 `~725 cs/格`）仍快于 `chilled s=0.37`（均速 `~901 cs/格`）。且减速使固定硬直翻倍（`207 → 413 cs`）。

---

## 2. 精确引擎机制与可执行计算器

### 2.1 已核验引擎规则（PC EN `1.0.0.1051`）

| 机制 | 精确参数 / 行为 |
| --- | --- |
| 速度与步态 | `mVelX`（`+0x34`）`~ U(0.23, 0.37)`；非匀速 `anim_walk` 49 帧（48 运动片段，`_ground` 总位移 `124.1 px`），周期平均速率 `v_avg = s × 0.47 × (49 / 48) ≈ 0.47979 × s` px/cs；减速时动画速率与每 cs 位移同乘 `0.5`。 |
| 砸击（`state 70`） | `anim_smash` 33 帧，基准 `16.0 fps`（减速 `8.0 fps`），进度 `0.64` 触发命中判定（未减速 `133 cs` / 全程减速 `265 cs`），播完退出（未减速 `207 cs` / 全程减速 `413 cs`）。硬直中途减速到期会实时切回 `16.0 fps`。 |
| 睡小喷（白天 PE） | `cost = 0`，全局快冷却 `751 cs`（**跨全行共享资源**）。白天 `sleeping = 1` 无需咖啡豆即可被巨人锁定并砸扁。种植带随机微偏移 `mX += Rand(10) - 5`（`-5..+4 px`）。 |
| 触发后立刻铲除 | 进入 `state 70` 后立刻铲除垫材，目标格次帧即恢复 `can_plant = True`（绕开被砸植物约 `200 cs` 占格），且巨人**仍完整执行 `207 / 413 cs` 硬直并重随 `Speed()`**。 |
| 半血投掷（`state 69`） | `UpdateZombieGargantuar` 中投掷判断**先于**砸击判断。若 `has_imp && hp < max_hp / 2 && mPosX > 400`（白眼 `< 1500` / 红眼 `< 3000`），优先进入 `state 69`（`anim_throw` 34 帧 @ `24 fps`：未减速 `105 cs` 扔出 / `142 cs` 退出；减速 `210 / 284 cs`），退出同样调用 `StartWalkAnim()` → `PickRandomSpeed()`。 |
| 攻击框与栈位确定性 | 巨人攻击框横向 `[mX - 30, mX + 59]`（`mX = int(mPosX)`）；1 起算列号 `c` 普通植物 `plant.mX = 80c - 40`（小喷另加 `Rand(10) - 5`），受击框 `[plant.mX + 10, plant.mX + 70]`；横向重叠 `≥ 20 px` 触发（普通植物即 `80c - 69 ≤ mX ≤ 80c + 40`）。命中帧（进度 `0.64`）重新执行 `FindPlantTarget`：按 `Board::IteratePlants` **严格升序扫描 `Index = id & 0xFFFF`**，对**首个**重叠植物所在整格调用 `SquishAllInSquare`。`DataArrayAlloc` 优先复用 `mFreeListHead`（LIFO 空闲槽链表，前帧铲除或销毁释放），否则递增 `mMaxUsedCount`。因此当垫材（`idx_pad`）与防线植物（`idx_front`）同时在攻击框内重叠时，结果 **100% 确定**：`idx_pad < idx_front` 砸垫材、`idx_front < idx_pad` 砸防线。 |

### 2.2 直接可运行 Python 计算器

```python
import math

S_MIN, S_MAX = 0.23, 0.37
K_PX_PER_CS = 0.47 * 49.0 / 48.0  # 0.4797916667 px/cs per unit speed
TILE_PX = 80.0
E_INV_S = math.log(S_MAX / S_MIN) / (S_MAX - S_MIN)  # 3.395884
S_NEUTRAL = 1.0 / E_INV_S  # 0.294474


def eval_pad_ev(speed: float, tiles_left: float, chilled: bool = True) -> dict:
    """Compute exact expected time gain (cs) of triggering one Gargantuar smash now."""
    mult = 2.0 if chilled else 1.0
    stall_cs = 413.0 if chilled else 207.0
    t_tile_now = mult * TILE_PX / (K_PX_PER_CS * speed)
    t_tile_exp = mult * TILE_PX * E_INV_S / K_PX_PER_CS
    dt_per_tile = t_tile_exp - t_tile_now
    total_ev_cs = stall_cs + tiles_left * dt_per_tile
    p_slower = max(0.0, min(1.0, (speed - S_MIN) / (S_MAX - S_MIN)))
    breakeven = (stall_cs / (-dt_per_tile)) if dt_per_tile < 0 else math.inf
    return {
        "speed": speed,
        "chilled": chilled,
        "p_slower": p_slower,
        "p_ge_033": max(0.0, (S_MAX - 0.33) / (S_MAX - S_MIN)),
        "t_tile_now_cs": t_tile_now,
        "t_tile_exp_cs": t_tile_exp,
        "dt_per_tile_cs": dt_per_tile,
        "ev_cs": total_ev_cs,
        "breakeven_tiles": breakeven,
    }


def trigger_x_range(col_1based: int, jitter_x: int = 0) -> tuple[int, int]:
    """Inclusive Gargantuar int(mPosX) range achieving >= 20 px overlap with normal plant at col."""
    plant_x = 80 * col_1based - 40 + jitter_x
    return (plant_x - 29, plant_x + 80)


if __name__ == "__main__":
    print(f"E[1/S]={E_INV_S:.5f}, s*={S_NEUTRAL:.4f}")
    print("s     | P(slow) | norm cs/t | chill cs/t | dT/t(norm) | dT/t(chill) | EV(3t,chill) | BE(tiles)")
    for s in [0.37, 0.36, 0.34, 0.32, 0.30, 0.28, 0.25, 0.23]:
        rn = eval_pad_ev(s, 3.0, chilled=False)
        rc = eval_pad_ev(s, 3.0, chilled=True)
        be = f"{rc['breakeven_tiles']:.2f}" if math.isfinite(rc["breakeven_tiles"]) else "inf"
        print(
            f"{s:5.2f} | {rc['p_slower']*100:6.1f}% | {rn['t_tile_now_cs']:9.1f} | "
            f"{rc['t_tile_now_cs']:10.1f} | {rn['dt_per_tile_cs']:+10.1f} | "
            f"{rc['dt_per_tile_cs']:+11.1f} | {rc['ev_cs']:+12.1f} | {be:>9}"
        )
```

参考输出（未减速 `E[T/格] = 566.2 cs`，减速 `E[T/格] = 1132.5 cs`，中性阈值 `s* ≈ 0.2945`）：

| `s` | `P(变慢)` | 未减速 `cs/格` | 减速 `cs/格` | 未减速 `ΔT/格` | 减速 `ΔT/格` | 减速剩 3 格期望收益 | 盈亏平衡距离（格） |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `0.37` | `100.0%` | `450.6` | `901.3` | `+115.6` | `+231.2` | **`+1106.5 cs`** | `∞` |
| `0.36` | `92.9%` | `463.2` | `926.3` | `+103.1` | `+206.1` | **`+1031.4 cs`** | `∞` |
| `0.34` | `78.6%` | `490.4` | `980.8` | `+75.8` | `+151.6` | **`+867.9 cs`** | `∞` |
| `0.32` | `64.3%` | `521.1` | `1042.1` | `+45.2` | `+90.3` | **`+684.0 cs`** | `∞` |
| `0.30` | `50.0%` | `555.8` | `1111.6` | `+10.4` | `+20.9` | `+475.6 cs` | `∞` |
| `0.28` | `35.7%` | `595.5` | `1191.0` | `-29.3` | `-58.5` | `+237.4 cs` | `7.05` |
| `0.25` | `14.3%` | `667.0` | `1333.9` | `-100.7` | `-201.5` | **`-191.4 cs`** | **`2.05`** |
| `0.23` | `0.0%` | `725.0` | `1449.9` | `-158.7` | `-317.5` | **`-539.4 cs`** | **`1.30`** |

---

## 3. 推演与搜索直接方案（Agent Rollout Protocol）

1. **候选生成门控**
   - 仅当目标巨人满足 `eval_pad_ev(s, tiles_left, chilled)["ev_cs"] > 0` 且处于明显高期望区间（例如 `s > s*`，优先 `s ≥ 0.33`）时，将提前垫纳入候选分支。
   - 若 `has_imp && hp < max_hp / 2 && x > 400`，跳过提前垫（它会先触发 `state 69` 投掷并自动完成一次速度重随）。
   - 若无法直接读取 `Speed()`，**禁止用 `< 100 cs` 的 `Δx / Δt` 差分估计 `s`**：非匀速步态片段范围 `0.0–5.4`，短窗口误差极大（见第 4 节实验 B 实测）。

2. **候选动作形态**
   - **`pad(row, col)`**：在防线右侧空陆地格种植小喷，满足 `int(mPosX) > 80 * col_front + 40`；若与前排植物存在攻击框双重叠，必须先校验 `idx_pad < idx_front`（按第 2.1 节栈位规则，不满足则不得放置）。注意小喷 `jitter_x ∈ [-5, +4]` 导致的 `trigger_x_range` 边界波动。
   - **`pad_and_shovel(row, col)`**：种植后推进至巨人进入 `state 70`，次帧立刻 `shovel(pad_id)`。优先用于需要缩短占格时间、避开后续植物被卡格（约 `200 cs`）或避免阻挡同路其他单位的场景。

3. **Rollout 必检剪枝与副作用**
   - **回读重随后的真实 `Speed()`**：`s = 0.36` 重随一次仍有 `28.6%` 概率落在 `≥ 0.33`（`7.1%` 概率 `≥ 0.36`）。`state 70 → 0` 后必须读取新速度，据此保留、剪枝或追加下一步动作。
   - **控丑与同路干扰**：确认垫材不会在忧郁菇（曾）射程外提前截停小丑（否则破坏控丑）；同时确认垫材不会被冰车碾掉或被同路快速啃食僵尸在巨人进入触发框前清掉。优先用 `pad_and_shovel` 压缩垫材滞留窗口。
   - **全局 CD 机会成本**：小喷 `751 cs` CD 为全 6 行共享资源。评估时比较「消耗在此路」与「保留给未来窗口内更高优先级行」的全盘收益，不单独按单路局部收益拍板。
   - **同父对照 RNG 扰动**：种小喷（随机偏移、动画速率、眨眼倒计时）及 `PickRandomSpeed()` 均消耗 RNG，会偏移同父分支的下游随机流。评价必须基于完整分支终态，不得将其他行/后续波次的全部差异归因于本次停步。

---

## 4. PC EN `1.0.0.1051` 实机验证记录

以下实验通过 `pvz-api` + `pvz-worker-wine:0.4.0-rc.1` 在白天泳池无尽（`mode=13`、`start_flags=2022`、`seed=1773310299`）逐帧实测采集：

| 实验 | 场景与输入 | 实机观测结果 | 验证结论 |
| --- | --- | --- | --- |
| **A. 未减速白天睡小喷** | `row=5, col=8`，小喷 `sleeping=1`（无咖啡豆），目标 `x=693.832`、`s=0.369299` | `enter=1465 (x=680.905)`，`crushed=1598`（**`133 cs`**），`exit=1672`（**`207 cs`**），`Speed: 0.369299 → 0.258462`。另测同局连续垫材：`0.320928 → 0.248747`、`0.369299 → 0.368818 → 0.303732`，均精确 `207 cs`，且 `state 70` 期间 `x` 零漂移（`drift=0.000000`）。 | 睡小喷无需唤醒；命中 `133 cs` / 退出 `207 cs` 与单精度模拟完全一致；收手必重随 `Speed()`。 |
| **B. 减速白天睡小喷** | 冰+豆减速后全程减速（`slow=1348`），`row=5, col=8`；另有半途到期组（`slow=398`）及 `200 cs` 减速行走测速 | 全程减速：`enter=2362`，`crushed=2627`（**`265 cs`**），`exit=2775`（**`413 cs`**），`Speed: 0.369299 → 0.250045`。半途到期：`dur=405 cs`，`Speed: 0.369299 → 0.335106`。`200 cs` 减速行走实测位移 `34.610 px`（周期均值仅 `17.719 px`）。 | 减速命中 `265 cs` / 退出 `413 cs` 精确吻合；中途减速消失实时恢复 `16 fps`；验证短窗口差分测速显著失真。 |
| **C. 半血投掷优先与重随** | 白眼 `id=3751149598`（`hp=1200 < 1500`、`x=759.82 > 400`），攻击框内有小喷 | `1259`: 退出 `state 70`（`0.369299 → 0.265187`）→ `1260`: 立即进 `state 69` → `1402`: 投掷结束（**`142 cs`**，`0.265187 → 0.276634`）→ `1414`: 才进入下次 `state 70`。 | 投掷优先级高于砸击；投掷退出同样触发 `PickRandomSpeed()` 重随。 |
| **D. 栈位 `Index()` 确定性** | 目标 `x=591.56` 同时重叠 `col=7` 向日葵与 `col=8` 胆小菇 | **D1**（向日葵 `idx=20` < 胆小菇 `idx=21`）：`150 cs` 后仅剩 `idx=20` 且 `crushed=1`（砸向日葵）。**D2**：先铲除 `idx=0` 并推进 `1 cs` 释放槽位后再种胆小菇（获得 `idx=0` < 向日葵 `idx=20`）：`150 cs` 后 `idx=0` 为 `crushed=1`，向日葵 `idx=20` 为 `crushed=0`（存活）。 | 双重叠时 `FindPlantTarget` 严格按 `Index = id & 0xFFFF` 升序命中，结果 100% 确定。 |
| **E. 触发后立刻铲除** | 进入 `state 70`（`tick=1472`）后立刻 `shovel` 垫材，次帧查询 `can_plant` | 次帧 `can_plant = True`（无约 `200 cs` 占格），巨人仍于 `tick=1679` 退出（**`207 cs`**），`Speed: 0.369299 → 0.322576`。 | 立刻铲除不中断硬直、不取消重随，可显著降低占格与干扰风险。 |

---

## 5. 观测字段与参考依据

### AvZ 上游观测字段（[`c42676c269b5b482a1eb9203a5b979e9d8a2a5c7/inc/avz_pvz_struct.h`](https://github.com/guajun/AsmVsZombies/blob/c42676c269b5b482a1eb9203a5b979e9d8a2a5c7/inc/avz_pvz_struct.h)）

| 字段方法 | 源码位置 | 用途 |
| --- | --- | --- |
| `Abscissa()` | [`L734-L736`](https://github.com/guajun/AsmVsZombies/blob/c42676c269b5b482a1eb9203a5b979e9d8a2a5c7/inc/avz_pvz_struct.h#L734-L736) | 僵尸横坐标（`+0x2C`） |
| `Type()` | [`L744-L746`](https://github.com/guajun/AsmVsZombies/blob/c42676c269b5b482a1eb9203a5b979e9d8a2a5c7/inc/avz_pvz_struct.h#L744-L746) | `23` 白眼 / `32` 红眼 |
| `Hp()` | [`L749-L751`](https://github.com/guajun/AsmVsZombies/blob/c42676c269b5b482a1eb9203a5b979e9d8a2a5c7/inc/avz_pvz_struct.h#L749-L751) | 判断是否低于半血投掷阈值 |
| `State()` / `IsHammering()` | [`L773-L775`](https://github.com/guajun/AsmVsZombies/blob/c42676c269b5b482a1eb9203a5b979e9d8a2a5c7/inc/avz_pvz_struct.h#L773-L775), [`L796-L798`](https://github.com/guajun/AsmVsZombies/blob/c42676c269b5b482a1eb9203a5b979e9d8a2a5c7/inc/avz_pvz_struct.h#L796-L798) | `69` 投掷、`70` 砸击 |
| `Speed()` | [`L806-L808`](https://github.com/guajun/AsmVsZombies/blob/c42676c269b5b482a1eb9203a5b979e9d8a2a5c7/inc/avz_pvz_struct.h#L806-L808) | 横向相对速度参数（`+0x34`） |
| `AttackAbscissa()` | [`L836-L838`](https://github.com/guajun/AsmVsZombies/blob/c42676c269b5b482a1eb9203a5b979e9d8a2a5c7/inc/avz_pvz_struct.h#L836-L838) | 攻击判定矩形横坐标（`+0x9C`） |
| `SlowCountdown()` / `FreezeCountdown()` | [`L846-L848`](https://github.com/guajun/AsmVsZombies/blob/c42676c269b5b482a1eb9203a5b979e9d8a2a5c7/inc/avz_pvz_struct.h#L846-L848), [`L856-L858`](https://github.com/guajun/AsmVsZombies/blob/c42676c269b5b482a1eb9203a5b979e9d8a2a5c7/inc/avz_pvz_struct.h#L856-L858) | 减速与冻结剩余倒计时 |
| `Index()` | [`L881-L883`](https://github.com/guajun/AsmVsZombies/blob/c42676c269b5b482a1eb9203a5b979e9d8a2a5c7/inc/avz_pvz_struct.h#L881-L883) | 栈位槽索引（植物同构 `id & 0xFFFF`，用于双重叠目标判定） |

### 社区与静态依据

- PVZ Wiki：[《攻略:僵尸速度》](https://wiki.pvz1.com/doku.php?id=攻略:僵尸速度)、[《技术:精确数据》](https://wiki.pvz1.com/doku.php?id=技术:精确数据)、[《技术:内存基址》](https://wiki.pvz1.com/doku.php?id=技术:内存基址)、[《教程:僵尸图鉴》](https://wiki.pvz1.com/doku.php?id=教程:僵尸图鉴)、[《教程:植物图鉴》](https://wiki.pvz1.com/doku.php?id=教程:植物图鉴)。
- PC 英文 `1.0.0.1051` 二进制与资源静态核对：`PickRandomSpeed` 区间 `[0.23, 0.37]`、`UpdateZombieGargantuar` → `StartWalkAnim` → `PickRandomSpeed` 调用链、`Zombie_gargantuar.reanim.compiled` 轨道帧段参数（`anim_walk` 49 帧 / `124.1 px`、`anim_smash` 33 帧 / `16 fps`、`anim_throw` 34 帧 / `24 fps`）。
- 已知观测缺口：当前 `pvz-api` `native/online/bridge.cpp` 已序列化原始 `Speed()` 字段，但高层 `observe` JSON 视图尚未透出；Agent 若需直接读 `Speed()` 需读取底层轨迹字段或补全视图透传。
