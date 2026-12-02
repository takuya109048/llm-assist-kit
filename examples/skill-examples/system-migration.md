---
marp: true
theme: kit-slides
paginate: true
footer: "![logo](assets/logo.png)"
---

<!-- _class: cover -->

![bg](assets/background.png)

# 基幹システム移行計画

〇〇部 △△課
2026年12月2日

---

<!-- _class: image-right -->

## 移行の範囲

- 業務の処理とデータを新システムへ
- 画面は今のまま使う
- サーバーのクラウド化は来年度

![](assets/c3-layers.svg)

---

<!-- _class: image -->

## 移行の節目

![](assets/c6-milestones.svg)

---

<!-- _class: image -->

## 役割分担

![](assets/c4-swimlane.svg)

---

<!-- _class: image -->

## 移行の手順

![](assets/c1-sequence.svg)

---

<!-- _class: image -->

## 移行の状態と判断

![](assets/c2-states.svg)

---

<!-- _class: image-left -->

## データを移す順番

- 顧客と受注を先に移す
- <span class="red">**会計**</span>は最後にまとめて移す
- 順番を守らないと照合が合わない

![](assets/c7-dependencies.svg)

---

<!-- _class: image -->

## 遅れの原因

![](assets/c5-fishbone.svg)

---

<!-- _class: cols -->

## 対策

### すぐやること

- 手順書を最新にする
- 検証環境を 1 つ増やす

### 次にやること

- 兼務を減らす
- 重複した顧客を整理する
