---
status: proposed
date: 2026-12-18
decision-makers: ruanboyu
area: simd-neon
---

# D-003: 替代 x86 内联汇编 fht_avx.hpp 的 ARM NEON FHT 实现策略

## Context and Problem Statement

默认旋转器 FhtKacRotator（rotator.hpp）依赖 rabitqlib/utils/fht_avx.hpp（约 1.97 万行 FFHT 生成的 x86-64 AVX %%ymm 内联汇编），在 ARM64 上完全无法编译。rotator.hpp 实际仅调用 helper_float_6 到 helper_float_11（对应 2^6=64 至 2^11=2048 维的未归一化 Fast Walsh-Hadamard Transform）。需要决定 ARM64 下的 FHT 替代实现方式。

## Decision Drivers

* 在 GCC（ARM64 Linux）与 Apple Clang（macOS）上均能无警告编译并保持高性能
* 与 FFHT 数学结果一致（满足 FhtKacRotator 固定种子下的跨架构复现要求）
* 控制代码体积与维护成本，避免维护数万行手写汇编

## Considered Options

* 新增 rabitqlib/utils/fht_neon.hpp，手写 NEON C intrinsics（64-float 块寄存器内蝶形 + 外层 NEON 蝶形循环），覆盖 helper_float_6..11 及通用 fht_float
* 使用纯 C++ 标量蝶形循环实现 FHT，完全依赖编译器 -ftree-vectorize 自动向量化
* 仿照 FFHT 用代码生成脚本输出完全展开的 AArch64 内联汇编

## Decision Outcome

【暂待决策】当前倾向：新增 rabitqlib/utils/fht_neon.hpp，采用手写 NEON C intrinsics 实现（约 150~250 行）。AArch64 拥有 32 个 128-bit 向量寄存器，64-float 基础块（16 个 float32x4_t）可全程在寄存器内完成 6 级蝶形（stride 1/2 用 vtrn/vuzp，stride 4..32 直接 vaddq/vsubq），更大维度外层迭代调用基础块并做 NEON 蝶形；rotator.hpp 按架构条件包含 fht_avx.hpp 或 fht_neon.hpp。待确认是否需要同时支持大于 2^11 的通用 log_n 或仅覆盖 rotator 所需范围。

### Consequences

* rotator.hpp 需按架构条件包含 fht_avx.hpp（x86 AVX）或 fht_neon.hpp（ARM64 NEON）
* 相比纯标量方案能稳定利用寄存器内 shuffle，相比内联汇编避免 Clang/GCC 汇编语法差异
* 需在单元测试中验证 helper_float_6..11 与精确标量 WHT 在浮点误差容限内完全一致

## Pros and Cons of the Options

### 新增 rabitqlib/utils/fht_neon.hpp，手写 NEON C intrinsics（64-float 块寄存器内蝶形 + 外层 NEON 蝶形循环），覆盖 helper_float_6..11 及通用 fht_float

* Status: open

### 使用纯 C++ 标量蝶形循环实现 FHT，完全依赖编译器 -ftree-vectorize 自动向量化

* Status: open

### 仿照 FFHT 用代码生成脚本输出完全展开的 AArch64 内联汇编

* Status: open
