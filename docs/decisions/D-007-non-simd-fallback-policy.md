---
status: proposed
date: 2026-12-18
decision-makers: ruanboyu
area: simd-neon
---

# D-007: 非 AVX / 非 NEON 架构下 #else 分支的兜底策略

## Context and Problem Statement

目前 fastscan.hpp、highacc_fastscan.hpp、pack_excode.hpp、space.hpp、warmup_space.hpp 和 rotator.hpp 的 #else 分支多数在运行时打印错误并 exit(1)，而 space.hpp 的 ip16_fxu1_avx 在 #else 下甚至会静默返回 0.0f。新增 NEON 路径后，需要统一决定不支持架构的兜底行为。

## Decision Drivers

* 彻底消除 ip16_fxu1_avx 静默返回 0 等隐蔽正确性风险
* 为 NEON/AVX 差分单元测试提供可信赖的标量参考实现
* 避免在不支持的平台上编译成功但运行到热路径才崩溃

## Considered Options

* 为所有 SIMD kernel 提供简洁的可移植标量回退（#else 路径正确可运行，并可直接复用为差分测试参考）
* 在 #else 分支统一改为编译期 #error（仅允许 AVX512/AVX2/AArch64 NEON 编译），标量参考仅放在测试代码中
* 维持现有运行时 std::cerr + exit(1) 约定（仅修复 ip16_fxu1_avx 静默返回 0）

## Decision Outcome

【暂待决策】当前倾向：为所有 SIMD 算子补齐简洁的可移植标量回退（方案一），既能消除运行时 exit(1) 与 ip16_fxu1_avx 静默返回 0 的隐患，又能让差分测试直接对比 SIMD 实现与同一份标量语义；若团队明确不希望生产二进制静默退化到慢速标量，则改选编译期 #error（方案二）并在测试中维护独立标量参考。

### Consequences

* 方案一让代码具备架构无关可移植性（如 RISC-V / 调试关 SIMD），但需防范误编出无 SIMD 慢速二进制（可配编译期提示）
* 方案二在编译期即阻断无 SIMD 构建，防止线上意外性能退化，但测试需另写标量参考

## Pros and Cons of the Options

### 为所有 SIMD kernel 提供简洁的可移植标量回退（#else 路径正确可运行，并可直接复用为差分测试参考）

* Status: open

### 在 #else 分支统一改为编译期 #error（仅允许 AVX512/AVX2/AArch64 NEON 编译），标量参考仅放在测试代码中

* Status: open

### 维持现有运行时 std::cerr + exit(1) 约定（仅修复 ip16_fxu1_avx 静默返回 0）

* Status: open
