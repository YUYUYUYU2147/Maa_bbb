# MFW-PyQt6 OneBot 通知合并转发补丁

> 说明：这个补丁针对的是 **MFW-PyQt6 前端**（`overflow65537/MFW-PyQt6`），不是 Maa_bbb 本体。
> 之所以放在这里，是方便与 Maa_bbb 一起留存/合入。应用后 OneBot 通知的超长日志会按节点拆成合并转发发送。

## 背景

MFW-PyQt6 的 OneBot 通知是按一条 `text` 消息段通过 `/send_private_msg` 或 `/send_group_msg`
发出的。Maa_bbb 任务流结束时会把整段运行日志当作通知正文，一条消息很长，容易超限或被刷屏。

## 改动

- 新增配置 `OneBot_merge_forward`（默认 `false`），开关位于「设置 → 通知 → OneBot」对话框中的“合并转发：”。
- 开启后 `OneBot.send()` 改走 `/send_private_forward_msg` 或 `/send_group_forward_msg`：
  - 文本按 1800 字符拆成多个 `node`，标题和正文合并为节点内容；
  - 截图以 `base64://` 图片段放进合并转发节点；
  - 关闭时仍走原 `send_*_msg` 逻辑，行为不变。

## 应用到 MFW-PyQt6

在 MFW-PyQt6 仓库根目录执行：

```bash
git apply --3way ../Maa_bbb/mfw-onebot-merge-forward.patch
```

或者：

```bash
git am ../Maa_bbb/mfw-onebot-merge-forward.patch
```

## 涉及文件

- `app/common/config.py`：新增 `Notice_OneBot_merge_forward`
- `app/utils/notice.py`：`OneBot.msg_forward` / `build_forward_request`，`send()` 按开关选择
- `app/view/setting_interface/widget/notice_type.py`：OneBot 设置框新增合并转发开关
- `app/i18n/i18n.zh_CN.ts` / `zh_TW.ts` / `ja_JP.ts`：翻译
- `tests/test_notice_channels.py`：合并转发测试

## 验证

```bash
python -m unittest tests.test_notice_channels -v
```
