# magic-xbox-controller

用藍牙連線的 Xbox 手把控制 macOS 瀏覽器、滑鼠與投影片。

## 環境需求

- macOS（使用原生 Quartz `CGEvent` 發送快捷鍵、滑鼠與 pixel 級平滑捲動）
- 已透過藍牙配對的 Xbox 手把
- [uv](https://docs.astral.sh/uv/)（自動鎖定 Python 3.12）
- 終端機需開啟 **系統設定 → 隱私權與安全性 → 輔助使用（Accessibility）**

## 安裝與啟動

```bash
uv sync
```

### 啟動控制器

```bash
uv run xbox-ctrl
# 或加上 -v 顯示每次觸發的動作
uv run xbox-ctrl run -v
# 需要完全靜音時關閉震動
uv run xbox-ctrl run --no-rumble
```

### 偵測手把按鍵與軸數值

```bash
uv run xbox-ctrl inspect
```

### 關閉 macOS 西瓜鍵內建開啟 Game Center / Launchpad

如果按下中間的 Xbox 西瓜鍵會跳出 macOS 內建的 Game Center / Games / Launchpad，可在 **系統設定 → 遊戲控制器** 關閉 Home 鍵系統動作，或執行以下指令（需重新連線手把生效）：

```bash
defaults write com.apple.GameController bluetoothPrefsMenuLongPressAction -integer 0
defaults write com.apple.GameController bluetoothPrefsShareLongPressSystemGestureMode -integer -1
```

## 預設鍵位

所有鍵位、靈敏度與震動強度都可在 [profiles.yaml](profiles.yaml) 調整。

| 手把輸入 | 動作 | 快捷鍵 / 行為 |
|---|---|---|
| 左搖桿 上 / 下 / 左 / 右 | 平滑垂直與水平捲動（含主軸鎖定防誤偏） | Pixel 級捲動 |
| L3（下壓左搖桿） | 切換 App（`Cmd + Tab` 切換列） | 按一下叫出 → D-Pad 左/右或 LB/RB 挑 → A / L3 確認、LT / B 取消 |
| D-Pad 上 / 下 / 左 / 右 | 方向鍵（長按連發，PDF／簡報／選單通用） | `Up` / `Down` / `Left` / `Right` |
| LB / RB | 上一個 / 下一個分頁 | `Cmd + Shift + [` / `Cmd + Shift + ]` |
| View（左中雙框） / Menu（右中三條線） | 回到頁首 / 跳到頁尾 | `Home` / `End` |
| Guide（中間 Xbox 西瓜鍵） | 鎖定 / 暫停手把（放桌上防誤觸） | 切換鎖定狀態（鎖定時仍保留通知震動） |
| Share（中間下方截圖鍵） | 區域截圖（配合右搖桿 + A 拖曳或按空白鍵選視窗） | `Cmd + Shift + 4` |
| LT | 取消 / 退出全螢幕 | `Esc` |
| 右搖桿（360°） | 移動滑鼠游標（撞到螢幕邊界輕震提示） | 相對游標移動（含死區與加速曲線） |
| R3（下壓右搖桿） | 滑鼠精準模式切換（Sniper Mode） | 游標速度降為 35%（再按一下恢復） |
| A / B | 滑鼠左鍵（支援雙擊、三擊與拖曳） / 滑鼠右鍵 | Left Click / Right Click |
| X / Y | 瀏覽器上一頁 / 下一頁 | `Cmd + [` / `Cmd + ]` |
| RT | 播放投影片（Keynote） | `Cmd + Option + P`（Google Slides / PowerPoint 可改 `cmd+return`） |

## 震動回饋與系統通知

- 雙馬達震動回饋涵蓋：連線迎賓、App Switcher 切換棘輪、滑鼠點擊、游標觸及螢幕邊界、R3 精準模式切換、西瓜鍵鎖定/解鎖、截圖快門、頁首/頁尾、投影片播放。
- 透過監聽 macOS `usernoted` 通知事件，收到系統通知時會自動輕震兩下提醒（於 [profiles.yaml](profiles.yaml) 的 `haptics.on_notification` 可開關，`haptics.intensity` 可調全域強度）。

> 如果 macOS 關閉了「自然捲動」，把 `profiles.yaml` 裡的 `invert_y` / `invert_x` 改成 `true` 即可。
