## 我的AI 助理

> **目前是測試版** ，使用 NVIDIA GPU運算，需確定好相關驅動已安裝好


### 設定說明：
  - 複製.env.example 成為.env
  - 設定.env 環境變數依需求調整，MODEL_NAME請依照下載的模型設定例如 "gpt-oss-20b"

#### Docker (Ubuntu 22)：
  - 安裝 Docker 與 NVIDIA Container Toolkit 
```
# 安裝 Docker
curl -fsSL https://get.docker.com | sh

# 安裝 nvidia-container-toolkit
distribution=$(. /etc/os-release;echo $ID$VERSION_ID)
curl -s -L https://nvidia.github.io/libnvidia-container/gpgkey | sudo apt-key add -
curl -s -L https://nvidia.github.io/libnvidia-container/$distribution/libnvidia-container.list | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt update
sudo apt install -y nvidia-container-toolkit

# 啟用 GPU 支援
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker

```
  - 服務啟動 `docker compose up -d --build`
  - 下載模型 `docker exec -it ollama ollama pull gpt-oss:20b`
  >若顯示卡太差請改用 llama3.1:8b
  - 瀏覽 http://127.0.0.1:8080

### 直接python執行：
  > MacOS 或 Windows 可以用此方式執行
  - Python3 請使用3.9版以上
  - 安裝依賴 
```
    python3 -m venv venv && source venv/bin/activate
    pip3 install -r requirements.txt
```
  - 安裝並啟動 Ollama -> https://ollama.com/download
  - 下載模型 `ollama pull gpt-oss:20b`
  - 啟動主程式 `python3 app.py`
  - 瀏覽 http://127.0.0.1:8080

### 其他說明：
> 若需要使用 Telegram bot ，請解除docker-compose.yml 45行至54行註解，並依需求設定.env
> 為安全有使用限制chat id才能用Telegram bot， 需設定.env 的TELEGRAM_ALLOWED_CHATS

### 展示圖：
<img width="70%" src="https://github.com/AIKULIN/my_ai/blob/main/Schematic.png"> 