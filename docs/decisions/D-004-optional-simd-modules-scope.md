---
status: proposed
date: 2026-12-18
decision-makers: ruanboyu
area: simd-neon
---

# D-004: 非硬阻塞 SIMD 模块（hnswlib、rescale_search 及已有 Eigen 回退算子）的纳入范围

## Context and Problem Statement

除硬阻塞的 FastScan/pack_excode/space/warmup_space/rotator 外，仓库内有三类模块在 ARM64 已有回退路径但性能未充分 NEON 化：1) vendored hnswlib（仅 coarse=hnsw 使用，当前退化为纯标量且禁用 prefetch）；2) rescale_search.hpp（仅影响建索引速度，可回退到精确标量 event_sweep）；3) space.hpp 中已有 Eigen 回退的 scalar_quantize_optimized 与 ip16_fxu8_avx（IRQ 精排热路径）。

## Decision Drivers

* 保证主配置（coarse=irq + ExBits/Raw）在 ARM64 上的建库与查询性能无明显短板
* 平衡首期交付范围与修改 vendored 第三方库（hnswlib）的维护成本

## Considered Options

* 全量纳入：本期一并完成 hnswlib NEON（L2/IP + prefetch）、rescale_search float64x2_t 及 space.hpp 全部算子 NEON 化
* 主路径优先：完成 space.hpp 全部热路径与 rescale_search float64x2_t，延后修改 vendored hnswlib
* 最小可用：仅实现硬阻塞热路径 + ip16_fxu8/l2sqr_f32_u8/ip_f32_u8，延后 rescale_search NEON 与 hnswlib NEON

## Decision Outcome

【暂待决策】当前计划 I-2 默认按全量范围列出了 S-8（rescale_search）与 S-9（hnswlib），但在动工前可按优先级裁剪。建议至少把 ip16_fxu8_avx（IRQ 粗量化精排热路径）和 l2sqr_f32_u8/ip_f32_u8（store=raw 热路径）纳入本期；hnswlib 与 rescale_search 是否同期纳入，取决于是否要在 ARM64 上跑 coarse=hnsw 对比实验及大规模建索引基准。定案后可同步调整 I-2 中 S-8/S-9 状态。

### Consequences

* 若延后 hnswlib，可保持 rabitqlib/third/hnswlib/ 零改动，但 coarse=hnsw 在 ARM64 性能偏弱
* 若延后 rescale_search，仅需修复其 <immintrin.h> 条件包含，建索引正确性不受影响
* 若全量纳入，I-2 的 S-8、S-9 无需删减，可一次性覆盖全部代码路径

## Pros and Cons of the Options

### 全量纳入：本期一并完成 hnswlib NEON（L2/IP + prefetch）、rescale_search float64x2_t 及 space.hpp 全部算子 NEON 化

* Status: open

### 主路径优先：完成 space.hpp 全部热路径与 rescale_search float64x2_t，延后修改 vendored hnswlib

* Status: open

### 最小可用：仅实现硬阻塞热路径 + ip16_fxu8/l2sqr_f32_u8/ip_f32_u8，延后 rescale_search NEON 与 hnswlib NEON

* Status: open
