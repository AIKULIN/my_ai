FROM nvidia/cuda:12.2.0-base-ubuntu22.04

# 基本環境
RUN apt-get update && apt-get install -y \
    python3 python3-pip python3-venv git curl wget unzip \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 複製程式碼
COPY requirements.txt /app/
RUN pip3 install --no-cache-dir -r requirements.txt

COPY . /app

# 安裝 Ollama
RUN curl -fsSL https://ollama.com/download/OllamaLinuxInstaller.sh | sh

# 預先下載 GPT-OSS-20B
RUN ollama pull gpt-oss:20b-q4 || true

EXPOSE 8080
CMD ["gunicorn","-w","1","--threads","4","-b","0.0.0.0:8080","--timeout","1800","app:app"]
