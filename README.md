# wp-export-to-markdown

WordPress のエクスポートファイル（WXR/XML）を Hugo / Obsidian 互換の Markdown に変換する CLI ツールです。画像のダウンロードにも対応しています。

## 特徴

- WordPress WXR（XML）エクスポートファイルを解析
- HTML を Markdown に変換（見出し、リスト、太字、コードブロック、引用など）
- 画像を自動ダウンロードし、ローカル相対パスに書き換え
- WordPress ショートコード対応（`[caption]`, `[gallery]`, `[embed]`）
- Hugo の [Page Bundles](https://gohugo.io/content-management/page-bundles/) 形式で出力
- YAML フロントマター付き（title, date, draft, categories, tags, aliases）
- Obsidian でもそのまま利用可能

## インストール

```bash
git clone https://github.com/yourname/wp-export-to-markdown.git
cd wp-export-to-markdown
pip install -r requirements.txt
```

## 使い方

### WordPress からエクスポート

WordPress 管理画面 → ツール → エクスポート → すべてのコンテンツ → エクスポートファイルをダウンロード

### 変換

```bash
# 基本（画像ダウンロード付き）
./wp-to-markdown.sh export.xml

# 出力先を指定
./wp-to-markdown.sh export.xml -o ./hugo-content

# 画像ダウンロードなし
./wp-to-markdown.sh export.xml --no-download-images

# 投稿のみ変換（固定ページを除外）
./wp-to-markdown.sh export.xml --post-types post
```

初回実行時に依存パッケージが自動でインストールされます。

### オプション

| オプション | デフォルト | 説明 |
|---|---|---|
| `-o`, `--output` | `./output` | 出力ディレクトリ |
| `--download-images` / `--no-download-images` | 有効 | 画像ダウンロードの有無 |
| `--post-types` | `post,page` | 変換する投稿タイプ（カンマ区切り） |

## 出力形式

```
output/
└── content/
    ├── posts/
    │   └── my-post/
    │       ├── index.md      # 記事本文 + フロントマター
    │       ├── photo1.jpg    # ダウンロードされた画像
    │       └── photo2.png
    └── pages/
        └── about/
            └── index.md
```

### フロントマターの例

```yaml
---
title: 記事タイトル
date: '2024-06-15 10:30:00'
draft: false
slug: my-post
author: admin
categories:
- テクノロジー
tags:
- WordPress
- Hugo
aliases:
- /2024/06/15/my-post/
- /?p=42
---
```

## Hugo での利用

出力された `content/` ディレクトリを Hugo プロジェクトにコピーするだけで利用できます。

```bash
python3 wp_to_markdown.py export.xml -o ./my-hugo-site
```

## Obsidian での利用

出力された `content/posts/` ディレクトリを Obsidian Vault にコピーしてください。各記事がフォルダ単位で画像と一緒にまとまっているため、そのまま閲覧・編集できます。

## 依存関係

- Python 3.7+
- [lxml](https://lxml.de/) — XML パーサー
- [markdownify](https://github.com/matthewwithanm/python-markdownify) — HTML → Markdown 変換
- [requests](https://docs.python-requests.org/) — 画像ダウンロード
- [PyYAML](https://pyyaml.org/) — フロントマター生成
- [click](https://click.palletsprojects.com/) — CLI フレームワーク

## ライセンス

MIT
