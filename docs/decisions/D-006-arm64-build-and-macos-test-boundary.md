---
status: proposed
date: 2026-12-18
decision-makers: ruanboyu
area: simd-neon
---

# D-006: ARM64 编译旗标与 macOS Apple Silicon / ARM64 Linux 测试边界

## Context and Problem Statement

CMakeLists.txt 目前硬编码 -march=native -fopenmp 且强依赖 Linux libaio（找不到直接 FATAL_ERROR），memory.hpp 也无条件使用 Linux 专有的 MADV_HUGEPAGE。生产部署面向 ARM64 Linux（含 libaio），但本地开发机为 macOS Apple Silicon（arm64，无 libaio 与 MADV_HUGEPAGE）。需要明确跨平台编译旗标与本机验证边界。

## Decision Drivers

* 在 ARM64 Linux（GCC/Clang）与 Apple Silicon macOS（Apple Clang）上顺畅验证 NEON SIMD 正确性
* 保持非 SIMD 范围克制，不因本机测试把 Linux libaio I/O 层改造成跨 OS 工程
* 支持本机调优构建（native）与可移植 ARMv8-A 发行构建的切换

## Considered Options

* 按架构设置编译选项、用 #ifdef MADV_HUGEPAGE 保护，并在 CMake 增加不依赖 libaio 的独立 SIMD 单元测试目标（支持 macOS 与 ARM64 Linux）
* 仅支持 ARM64 Linux（不做 macOS 适配），全部编译与测试通过 Linux 容器或远程 ARM64 机器执行
* 额外为非 Linux 平台新增 POSIX pread 同步 I/O 后端，让三个完整可执行文件也在 macOS 编译运行

## Decision Outcome

【暂待决策】当前倾向：保留生产可执行文件对 Linux libaio 的依赖，仅在 CMakeLists.txt 中按架构区分 ISA/OpenMP 选项、在 memory.hpp 中给 MADV_HUGEPAGE 加 #ifdef 保护，并新增独立的 SIMD 单元测试目标（如可选开关 RABITQ_BUILD_SIMD_TESTS，在仅构建单测时不强求 libaio）。这样开发期在 Apple Silicon Mac 上就能即时编跑全部 NEON 单测，同时避免把 I/O 后端改造混入 SIMD 范围。

### Consequences

* macOS Apple Silicon 本机可直接编译运行 V-2 全部 NEON 单元测试
* 三个生产二进制（build_invlist/build_coarse/querying）的端到端验证 V-3 仍在 ARM64 Linux 执行
* CMakeLists.txt 需避免与 FindOpenMP 重复叠加 -fopenmp（防止 Apple Clang 报错）

## Pros and Cons of the Options

### 按架构设置编译选项、用 #ifdef MADV_HUGEPAGE 保护，并在 CMake 增加不依赖 libaio 的独立 SIMD 单元测试目标（支持 macOS 与 ARM64 Linux）

* Status: open

### 仅支持 ARM64 Linux（不做 macOS 适配），全部编译与测试通过 Linux 容器或远程 ARM64 机器执行

* Status: open

### 额外为非 Linux 平台新增 POSIX pread 同步 I/O 后端，让三个完整可执行文件也在 macOS 编译运行

* Status: open
