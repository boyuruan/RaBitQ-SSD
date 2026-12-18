---
status: proposed
date: 2026-12-18
decision-makers: ruanboyu
area: simd-neon
---

# D-001: 目标 ARM 指令集基线（AArch64 基础 NEON vs. ARMv7 / 可选扩展）

## Context and Problem Statement

RaBitQ-SSD 多个 SIMD 热路径依赖 16 字节查表（vqtbl1q_u8）、双精度向量（float64x2_t，rescale_search.hpp）和水平归约/高位宽化（vaddvq_*、vmovl_high_*），这些指令仅在 64 位 AArch64 NEON 上提供。需要确定 NEON 移植的最低目标指令集基线，以及是否同期支持 32 位 ARMv7 或 ARMv8.2+ 扩展（DotProd/SVE）。

## Decision Drivers

* 覆盖主流 64 位 ARM 服务器（Graviton / Kunpeng / Ampere）及 Apple Silicon 桌面开发机
* FastScan 依赖单指令 16 字节 LUT 查表 vqtbl1q_u8，rescale_search 依赖 IEEE-754 float64x2_t
* 控制多套指令集后端的维护与测试复杂度

## Considered Options

* 仅支持 AArch64 ARMv8-A 基础 NEON（defined(__aarch64__) && defined(__ARM_NEON)），暂不包含 ARMv7 与 SVE/DotProd
* 同时兼容 32 位 ARMv7 NEON（用 vtbl2_u8 拆分查表并放弃双精度向量）
* 在 AArch64 基础 NEON 之外同期增加 ARMv8.2+ DotProd 或 SVE/SVE2 特化路径

## Decision Outcome

【暂待决策】当前倾向：仅以 AArch64 ARMv8-A 基础 NEON（__aarch64__ && __ARM_NEON）为基线。该基线在所有 ARM64 处理器上均为强制特性，无需运行时特性探测，且能完整覆盖 vqtbl1q_u8、vcntq_u8、float64x2_t 和 vaddvq_*。32 位 ARMv7 在 SSD 级向量检索场景几乎无实际需求且改动成本高；DotProd 对当前 f32×u8/LUT/popcount 热路径收益有限，SVE 则无法在 Apple Silicon 及 Graviton 2/Ampere Altra 上使用。定案后将更新为 accepted 并补充未选方案的 reopen 条件。

### Consequences

* 所有 NEON kernel 统一以 #elif defined(__aarch64__) && defined(__ARM_NEON) 守卫
* 32 位 ARM 平台不走 NEON 路径（走兜底策略，详见 D-007）
* 未来如需在 Graviton 3/4 上利用 SVE/SVE2，可作为增量后端补充

## Pros and Cons of the Options

### 仅支持 AArch64 ARMv8-A 基础 NEON（defined(__aarch64__) && defined(__ARM_NEON)），暂不包含 ARMv7 与 SVE/DotProd

* Status: open

### 同时兼容 32 位 ARMv7 NEON（用 vtbl2_u8 拆分查表并放弃双精度向量）

* Status: open

### 在 AArch64 基础 NEON 之外同期增加 ARMv8.2+ DotProd 或 SVE/SVE2 特化路径

* Status: open
