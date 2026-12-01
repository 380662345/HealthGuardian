"""HealthGuardian 启动入口（PyInstaller 打包入口）。"""
from app.main import main

if __name__ == "__main__":
    raise SystemExit(main())
