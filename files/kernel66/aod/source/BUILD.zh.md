# 重建 Marble 6.6 显示模块

ROM 打包使用 `files/kernel66/vendor_dlkm/lib/modules/msm_drm.ko`。以下步骤用于审阅对应源码、重编模块和复核 ABI，独立于作者的 ROM 打包工作流。

## 构建输入

- [上游锁定清单](upstream-lock.json)记录 Marble 内核、外置模块、设备树和 Android LLVM r510928 的提交。`DISPLAY_SRC` 为外置模块树的 `qcom/opensource/display-drivers`。历史 ALS 与 Sixzone 的实际输入都在 [base](base/) 下。
- 使用对应 `6.6.144-4k-marble-r1` 的 ARM64 构建树和经过完整内核构建的输出目录。实际配置为 [kernel.config](base/kernel.config)。`KBUILD_OUT` 需要 `vmlinux`、`Module.symvers` 和构建时的生成文件。依赖还包括 MMRM、SecureMSM、Synx v1、Sync Fence、MSM External Display 的 `Module.symvers`。 [实测构建输入 SHA-256](base/build-inputs.json)
- 发布构建校验内核提交、release、现有构建输入和 Clang 的 SHA-256。候选与目标 ROM 的基准 `msm_drm.ko` 需要通过同一证书的验签。独立移植使用另一套输入时，需重新建立对应锁定清单和签名基线。私钥由维护者在仓库外提供。

## 运行

```sh
# 不设置签名环境变量时，输出 msm_drm.unsigned.ko 供离线核查。
export MARBLE_SIGN_KEY=/path/to/compatible-signing-key.pem
export MARBLE_SIGN_CERT=/path/to/compatible-signing-key.x509
bash build-display.sh "$KERNEL_SRC" "$KBUILD_OUT" "$QCOM_OPENSOURCE" \
    "$QCOM_OPENSOURCE/display-drivers" "$CLANG_BIN" "$BASELINE_MSM_DRM_KO" "$OUTPUT_DIR"
```

脚本复制源码并依次应用原生光感兼容层、Sixzone 1.7、原生常显亮度命令、30 Hz HFP、净室 AOD 光感后端、热控限亮、线性调光、重绘保亮、故障恢复、SM7475 WB2 并发写回保护及 vblank IRQ 回滚重试补丁。通过 `git apply --check` 校验每步。随后运行源码回归，构建、去除调试节、检查导入和导出 CRC、KCFI 与 BTF 成员偏移，再使用 `scripts/sign-file` 签名并用 X.509 公钥验签。`MARBLE_AOD_CHECK_ONLY=1` 只执行补丁应用以及面板与低功耗状态切换回归。

热控回归覆盖常显已经升档后限值收紧、限值低于低亮档和为零、发送失败后重试、解除限值、正常 Doze 亮度提交、FOD、120 Hz 和 VM 不持有面板。DTBO 模式表和两条初始化命令对应 `patches/marble-m16t-*.patch`。该镜像以作者原始 DTBO 为底座，其他 DTBO 表项保留原载荷。替换设备树时须重新核对所用索引、容量与 AVB。
