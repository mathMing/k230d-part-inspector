@echo off
chcp 65001 >nul
echo 正在启动 正点原子 K230D BOX 案例 2 可视化展示平台...
echo 浏览器将打开 http://127.0.0.1:8090
start "" http://127.0.0.1:8090
uv run --with pyserial python "%~dp0server.py"
pause
