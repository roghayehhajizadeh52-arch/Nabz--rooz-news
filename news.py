name: Nabz Rooz News

on:
  push:
    branches:
      - main
  workflow_dispatch:
  schedule:
    - cron: "*/30 * * * *"

permissions:
  contents: write

jobs:
  publish:
    runs-on: ubuntu-latest

    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Run news engine
        run: python news.py
        env:
          BOT_TOKEN: ${{ secrets.BOT_TOKEN }}

      - name: Save seen news
        run: |
          git config user.name "Nabz Rooz Bot"
          git config user.email "actions@github.com"
          git add seen.json
          git diff --cached --quiet || git commit -m "Update seen news"
          git push
