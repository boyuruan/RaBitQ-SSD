---
status: proposed
date: 2026-12-18
decision-makers: ruanboyu
area: simd-neon
---

# D-002: 跨架构磁盘索引二进制兼容性与 SIMD 分发/命名策略

## Context and Problem Statement

pack_excode.hpp（1~7 bit 扩展码压缩）、fastscan::pack_codes（32 向量块排布）及 FhtKacRotator 的 flip_ 位序直接决定了落盘索引文件格式；而 highacc_fastscan 的 transfer_lut_hacc 仅生成查询期内存 LUT。同时 space.hpp 中的 8 个 excode 内积函数目前命名为 ip16_fxu*_avx / ip64_fxu*_avx 并通过编译期宏分发。需要决定跨架构索引兼容性及代码组织/命名风格。

## Decision Drivers

* 支持在 x86-64 上建索引并直接迁移到 ARM64 查询（及反向），避免引入按架构区分的索引版本号
* 保持与仓库现有编译期宏分发风格一致，尽量控制改动面
* AArch64 基础 NEON 为必选特性，本身不需要运行时 CPUID/HWCAP 分发

## Considered Options

* 严格保持与 x86-64 逐字节一致的磁盘格式；沿用编译期 #if/#elif 分发并保留现有 *_avx 符号名以最小化改动面
* 严格保持与 x86-64 逐字节一致的磁盘格式；将 *_avx 统一重构为架构中性命名（如 *_simd）或拆分独立 backend 文件
* 为 NEON 设计独立的磁盘打包格式，通过索引头字段区分架构版本

## Decision Outcome

【暂待决策】当前倾向：磁盘格式方面强烈建议与 x86-64（小端）保持 100% 逐字节二进制兼容——pack_codes 与 pack_excode（1~8 bit）原本就按 128-bit 块组织，天然适配 NEON 且无性能损失；仅查询期内存结构 transfer_lut_hacc 在 NEON 下改用 kRegBits=128（kLutPerIter=1）。分发方式上沿用编译期 #if/#elif。尚待确认的是函数命名：保留 ip*_fxu*_avx 符号名以减少外部引用变动，还是借此次改动统一重命名为架构中性的 *_simd（保留兼容别名）。

### Consequences

* 在固定 RABITQ_ROTATOR_SEED 时，x86-64 与 ARM64 生成的索引文件可互相加载查询
* transfer_lut_hacc 的 kRegBits=128 仅影响查询内存 Lut，不影响磁盘兼容
* 若重命名 *_avx 符号，需同步检查所有调用方和文档注释（如 initializer_irq.hpp）

## Pros and Cons of the Options

### 严格保持与 x86-64 逐字节一致的磁盘格式；沿用编译期 #if/#elif 分发并保留现有 *_avx 符号名以最小化改动面

* Status: open

### 严格保持与 x86-64 逐字节一致的磁盘格式；将 *_avx 统一重构为架构中性命名（如 *_simd）或拆分独立 backend 文件

* Status: open

### 为 NEON 设计独立的磁盘打包格式，通过索引头字段区分架构版本

* Status: open
