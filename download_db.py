# -*- coding: utf-8 -*-
"""
download_db.py — Download the FH6 vehicle physics database (fh6_db.sqlite)
FH6 车辆物理数据库下载脚本

Legal / 法律说明:
  This file contains NO game data. It only downloads the database from a
  public URL. The database contains game physics data, copyrighted by the
  original game publisher. For personal study only.
  本文件不包含任何游戏数据, 仅从公开地址下载数据库。
  数据库含游戏物理数据, 版权归原游戏厂商所有, 仅供个人学习研究。

Usage / 用法: python download_db.py [save path / 保存路径]
"""
import os
import sys
import urllib.request

# Public storage of the open-source project ForzaHorizon6TuneMaster
URL = "https://ncshtediehlmickwsiwa.supabase.co/storage/v1/object/public/fh6-tune-master/v2.3/fh6_db.sqlite"


def main():
    dest = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "fh6_db.sqlite")
    print(f"Downloading / 下载: {URL}")
    print(f"Save to / 保存到: {dest}")
    try:
        urllib.request.urlretrieve(URL, dest)
        size = os.path.getsize(dest)
        print(f"Done / 完成: {size/1024/1024:.1f} MB")
        print("Note / 提示: Database from the public storage of open-source project")
        print("ForzaHorizon6TuneMaster; for personal study only, not for commercial use.")
        print("数据库来自开源项目 ForzaHorizon6TuneMaster 的公开存储;")
        print("仅供个人学习研究, 请勿用于商业用途。")
    except Exception as e:
        print(f"Download failed / 下载失败: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
