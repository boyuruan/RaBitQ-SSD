---
status: proposed
date: 2026-12-18
decision-makers: ruanboyu
area: simd-neon
---

# D-005: scalar_quantize_optimized 在 NEON 下的浮点舍入与饱和窄化语义

## Context and Problem Statement

rabitqlib/utils/space.hpp 的 scalar_quantize_optimized<uint8_t/uint16_t> 用于查询 LUT 标量量化。现有 x86 AVX512/AVX2 主体使用 _mm*_cvtps_epi32（IEEE-754 向偶舍入 FE_TONEAREST），而尾部及回退函数 scalar_quantize_normal 使用 std::round / Eigen .round()（远离零舍入）。AArch64 同时提供单指令 vcvtnq_u32_f32（向偶）和 vcvtaq_u32_f32（远离零）。

## Decision Drivers

* 保持 ARM64 与 x86-64 在 FastScan LUT 量化结果上的一致性，避免跨架构 recall 漂移
* 防止浮点边界值（如 255.00001f 或微负误差）在窄化为 uint8/uint16 时发生整数回绕

## Considered Options

* 使用 vcvtnq_u32_f32（向偶舍入）+ 饱和窄化 vqmovn_u32/vqmovn_u16，与 x86 AVX 路径语义一致
* 使用 vcvtaq_u32_f32（远离零舍入）+ 饱和窄化 vqmovn_u32/vqmovn_u16，与 std::round / Eigen 回退路径完全一致
* 不手写 NEON 版本，直接复用 Eigen 的 scalar_quantize_normal（Eigen 内部已用 NEON 向量化）

## Decision Outcome

【暂待决策】当前倾向：使用 vcvtnq_u32_f32 + 饱和窄化 vqmovn（先钳位到非负再转无符号，或经 vcvtnq_s32_f32 + vqmovun_s32），既匹配 x86 AVX LUT 量化行为，又能杜绝边界值截断回绕。若更看重与标量尾部/Eigen 逐元素一致（方便单测做完全相等断言），可选 vcvtaq_u32_f32。定案将直接决定单元测试中对半整数边界的断言口径。

### Consequences

* 选 vcvtnq 时与 x86 AVX 主循环一致，但半整数边界（x.5）可能与 std::round 标量参考相差 1
* 选 vcvtaq 时与 std::round 及标量尾部严格逐元素一致，但与 x86 AVX 主循环在 x.5 处可能差 1
* 无论哪种舍入，使用饱和窄化（vqmovun/vqmovn）都比截断窄化更安全

## Pros and Cons of the Options

### 使用 vcvtnq_u32_f32（向偶舍入）+ 饱和窄化 vqmovn_u32/vqmovn_u16，与 x86 AVX 路径语义一致

* Status: open

### 使用 vcvtaq_u32_f32（远离零舍入）+ 饱和窄化 vqmovn_u32/vqmovn_u16，与 std::round / Eigen 回退路径完全一致

* Status: open

### 不手写 NEON 版本，直接复用 Eigen 的 scalar_quantize_normal（Eigen 内部已用 NEON 向量化）

* Status: open
