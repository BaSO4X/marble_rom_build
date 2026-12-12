# Marble 6.6 常显与双击唤醒

适用已验证的 HyperT `OS4.0.8.0.XPCCNXM` 与 `6.6.144-4k-marble-r1` 配对。面板为 M16T `36_0d_0b`。ROM 构建继续使用原有的文件覆盖与打包流程。

## 随 ROM 打包的产物

- `prebuilt/images/dtbo.img` 在索引 2 补回第四档 30 Hz，并在 Sleep Out 前恢复该面板的两条原厂初始化命令。其余 8 项 DTBO 载荷、选板参数及物理尺寸一致。
- `../vendor_dlkm/lib/modules/msm_drm.ko` 在该面板的 30 Hz 视频模式使用 HFP。在 LP2 中，光感在原生 20–245 DBV 范围内线性映射，热控可进一步降低上限。过渡每步最多 8 DBV，写后等待 34 ms。常显跨分钟重绘时保留已提交的亮度。上限低于低亮档时以较低 DBV 提交，指纹高亮期间留到常显路径恢复再应用。120 Hz 与亮屏沿用原路径。
- 沿用上游 6c6f73c 的 Goodix 模块，不再等待已移除的调试开关。预装应用将 `Settings.Secure.double_tap_to_wake` 同步到触控驱动。
- 匹配失败时，安装脚本将打包树中的显示模块恢复为 `fallback/msm_drm.ko`（上游 c707780）。该文件不打入匹配的 HyperT。
- 预装的 `MarbleAodAls-v5.apk` 使用标准唤醒型 `TYPE_LIGHT` 光感。小米 DozeService 仍负责常显状态和样式。ROM 打包固定 EROFS 时间戳，v5 使用单独的 APK 文件名，让 PackageManager 重新解析应用及权限。包名和签名证书沿用原版。脚本校验 product 策略、启动镜像与模块的配对，再向现有打包树接入预构建产物。其他底包沿用上游模块、上游 DTBO 和原产品文件。匹配底包的候选损坏或部分写入异常会终止构建。

| 产物 | SHA-256 |
| --- | --- |
| `dtbo.img` | `354e843d2f8b22c81d812df59271ebcb1a27bcd789518743e79e5c59a9068060` |
| `msm_drm.ko` | `3322c22f96472d500bd40a7626017b09384c5339b3652dbb40c2074de248457b` |
| `MarbleAodAls-v5.apk` | `fd8bc1dfd0ab546e5e3ddc443e4e11058d0cd5a83bebe457de58c61e8a6c25b6` |

## 源码与验收

应用源码和独立回放位于 `source/app`。可使用 JDK 17、Android SDK Platform 35 与 Build Tools 36.0.0 运行 `python3 source/app/build-app.py <SDK路径>`。已验证 APK 配对 `aod-service-cert.der` 的公钥映射。换签时应同时重新生成映射和已验证策略基线。

显示与触控差异位于 `source/patches`。触控补丁用于审阅已经进入上游基线的两模块。显示模块的重建脚本、底座补丁、内核配置、工具链和 ABI 检查均随源码提供。 [显示模块重建](source/BUILD.zh.md)

离线核对了 DTBO 独立 AVB 签名、三个模块的 PKCS#7、显示模块 727 项导入 CRC，以及 product 安装和重复执行。前版在 HyperT 实机确认 30 Hz HFP 文字完整、无横带、实体电源键唤醒正常。亮度后端实测完成暗→亮→暗，预装 APK 实测提交过升档。双击模块在 AOD 开关两个场景均有实体唤醒记录，启动设置同步有独立实测。热控修订为新编模块，已完成离线分支验证。完整 ROM 重打包、热控实机降档及最终组合重启后的两轮实体双击待复测。

上一版显示模块与 v4 APK 已在 HyperT A 槽配对验证。实机在 30 Hz DozeSuspend 下从 20 升到 245 DBV 用 1.881 秒，回落用 1.885 秒。两方向各 29 步，每步最多 8 DBV，亮屏及 120 Hz 全屏常显通过自动复测。自定义常显在暗处、台灯下和回到暗处的目测确认亮度够用，升降平顺。这里的数值是驱动回读，光学亮度未用仪器测量。

审查修订增加了亮度反转的限时重排、热控降档失败后的重试、LP1／LP2 失败返回与重试、30 Hz 光感订阅限制及前台用户核对。已通过离线回归和模块／APK 签名验证。整包重建和实机 120 Hz 功耗、用户切换及 AOD 回归待验收。

SM7475 的 WB2 在途写回持有路由、IRQ 和目标映射。匹配 WB_DONE 后登记 STOP 并交付 retire fence，清位锁存后释放映射和 IRQ。完成中断永久丢失时保留旧 fence 与映射，隔离后续写回，主屏继续提交。

实机验证覆盖 96×96 写回、30 Hz 常显唤醒、系统录屏和深睡恢复。系统录屏走虚拟显示，此次日志能直接对齐的硬件写回 ROI 为 96×96。

vblank IRQ 查询、注册或使能失败时撤销本轮引用。CRTC worker 在可睡眠上下文最多尝试三次，持续失败后由 100 ms 冷却期之后的下一次提交重新排队。10 轮 30/60/120 Hz 切换均以 animationEnd 结束，未在实机注入 IRQ 故障。
