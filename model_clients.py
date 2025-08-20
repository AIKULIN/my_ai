import os
import requests
from typing import List, Dict, Any


class ModelClient:
    def chat(self, messages: List[Dict[str, str]]) -> str:
        raise NotImplementedError

class OllamaClient(ModelClient):
    def __init__(self):
        self.base = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
        self.model = os.getenv("MODEL_NAME", "gpt-oss:20b")

    def chat(self, messages: List[Dict[str, str]]) -> str:
        url = f"{self.base}/api/chat"
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {
                "num_ctx": 2048,  # 真的需要多長再拉長，越長越慢
                "num_predict": 256,  # 限制最大回覆長度，越短越快
                "temperature": 0.3,
                "top_p": 0.9,
                "top_k": 40,
                # "num_thread": 8, # CPU輔助（按實際核心數調）
                "num_batch": 256,  # 批大小，能顯著提升 tokens / s（視顯存放大 / 減小）
                "num_gpu": 1,  # 使用的 GPU 張數（多卡可調）
                "num_gpu_layers": 24  # 盡量把層放到 GPU；顯存不足就降低
            }
        }
        r = requests.post(url, json=payload, timeout=600)
        r.raise_for_status()
        data = r.json()
        if "message" in data and "content" in data["message"]:
            return data["message"]["content"].strip()
        if "response" in data:
            return str(data["response"]).strip()
        raise RuntimeError(f"Unexpected Ollama response: {data}")


class OpenAICompatClient(ModelClient):
    def __init__(self):
        self.base = os.getenv("OPENAI_BASE_URL", "http://127.0.0.1:8000/v1")
        self.key = os.getenv("OPENAI_API_KEY", "sk-local")
        self.model = os.getenv("MODEL_NAME", "gpt-oss-20b")

    def chat(self, messages: List[Dict[str, str]]) -> str:
        url = f"{self.base}/chat/completions"
        headers = {"Authorization": f"Bearer {self.key}"}
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {
                "num_ctx": 2048, # 真的需要多長再拉長，越長越慢
                "num_predict": 256, # 限制最大回覆長度，越短越快
                "temperature": 0.3,
                "top_p": 0.9,
                "top_k": 40,
                #"num_thread": 8, # CPU輔助（按實際核心數調）
                "num_batch": 256, # 批大小，能顯著提升 tokens / s（視顯存放大 / 減小）
                "num_gpu": 1, # 使用的 GPU 張數（多卡可調）
                "num_gpu_layers": 24 # 盡量把層放到 GPU；顯存不足就降低
            }
        }
        r = requests.post(url, json=payload, headers=headers, timeout=600)
        r.raise_for_status()
        data = r.json()
        return data["choices"][0]["message"]["content"].strip()


def build_model_client() -> ModelClient:
    backend = os.getenv("MODEL_BACKEND", "ollama").lower()
    if backend == "openai":
        return OpenAICompatClient()
    return OllamaClient()