import os
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from openpyxl import load_workbook
import threading
import queue
import requests
import json
import base64
import re
import time
from io import BytesIO
from PIL import Image, ImageTk
from pathlib import Path

class OSSManager:
    def __init__(self):
        self.access_key_id = ""
        self.access_key_secret = ""
        self.bucket_name = ""
        self.endpoint = ""
        self.auth = None
        self.bucket = None
        self.oss_config_file = "oss_config.json"
        self.load_config()
    
    def load_config(self):
        if os.path.exists(self.oss_config_file):
            try:
                with open(self.oss_config_file, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                    self.access_key_id = config.get("access_key_id", "")
                    self.access_key_secret = config.get("access_key_secret", "")
                    self.bucket_name = config.get("bucket_name", "")
                    self.endpoint = config.get("endpoint", "")
                return True
            except:
                pass
        return False
    
    def save_config(self, access_key_id, access_key_secret, bucket_name, endpoint):
        config = {
            "access_key_id": access_key_id,
            "access_key_secret": access_key_secret,
            "bucket_name": bucket_name,
            "endpoint": endpoint
        }
        with open(self.oss_config_file, 'w', encoding='utf-8') as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
        self.access_key_id = access_key_id
        self.access_key_secret = access_key_secret
        self.bucket_name = bucket_name
        self.endpoint = endpoint
    
    def initialize_oss(self):
        try:
            import oss2
            self.auth = oss2.Auth(self.access_key_id, self.access_key_secret)
            self.bucket = oss2.Bucket(self.auth, self.endpoint, self.bucket_name)
            return True
        except Exception as e:
            print(f"[OSS] 初始化失败：{e}")
            return False
    
    def upload_image(self, local_file_path, folder_name="AIphotos"):
        try:
            import oss2
            
            if not self.bucket:
                if not self.initialize_oss():
                    return None, "OSS 初始化失败"
            
            try:
                folder_key = f"{folder_name}/"
                self.bucket.put_object(folder_key, b'')
            except Exception as e:
                pass
            
            timestamp = int(time.time() * 1000)
            _, ext = os.path.splitext(os.path.basename(local_file_path))
            object_name = f"{timestamp}{ext}"
            object_key = f"{folder_name}/{object_name}"
            
            with open(local_file_path, 'rb') as fileobj:
                file_content = fileobj.read()
            
            ext = ext.lower()
            content_types = {
                '.jpg': 'image/jpeg',
                '.jpeg': 'image/jpeg',
                '.png': 'image/png',
                '.gif': 'image/gif',
                '.webp': 'image/webp',
                '.bmp': 'image/bmp'
            }
            content_type = content_types.get(ext, 'application/octet-stream')
            
            headers = {'Content-Type': content_type}
            result = self.bucket.put_object(object_key, file_content, headers=headers)
            
            if result.status == 200:
                self.bucket.put_object_acl(object_key, oss2.OBJECT_ACL_PUBLIC_READ)
                oss_domain = self.endpoint.replace("https://", "")
                public_url = f"https://{self.bucket_name}.{oss_domain}/{object_key}"
                return public_url, "上传成功"
            else:
                return None, f"上传失败，状态码：{result.status}"
                
        except Exception as e:
            return None, f"上传失败：{str(e)}"


class NanoAPIClient:
    def __init__(self, api_key=None):
        self.api_key = api_key
        self.base_url = "https://api.lk888.ai"
        self.headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        self.session = requests.Session()
        adapter = requests.adapters.HTTPAdapter(
            pool_connections=10,
            pool_maxsize=20,
            max_retries=0,
            pool_block=False
        )
        self.session.mount('http://', adapter)
        self.session.mount('https://', adapter)
    
    def _request(self, method, endpoint, **kwargs):
        url = f"{self.base_url}{endpoint}"
        max_retries = 2
        retry_delay = 1
        
        timeout_config = {
            '/v1/media/generate': (10, 90),
            '/v1/media/status': (5, 30),
        }
        
        timeout = (10, 60)
        for path_prefix, t in timeout_config.items():
            if endpoint.startswith(path_prefix):
                timeout = t
                break
        
        for attempt in range(max_retries):
            try:
                response = self.session.request(
                    method, 
                    url, 
                    headers=self.headers, 
                    timeout=timeout,
                    **kwargs
                )
                
                if response.status_code >= 400:
                    error_msg = f"HTTP {response.status_code}: {response.text[:500]}"
                    if response.status_code == 429 and attempt < max_retries - 1:
                        wait_time = retry_delay * (attempt + 1)
                        time.sleep(wait_time)
                        continue
                    raise Exception(error_msg)
                
                content_bytes = response.content
                text = content_bytes.decode('utf-8')
                json_data = json.loads(text)
                
                if isinstance(json_data, dict):
                    code = json_data.get("code")
                    if code and code != 200:
                        error_msg = json_data.get("msg") or json_data.get("message") or "未知错误"
                        error_data = json_data.get("data", {})
                        if isinstance(error_data, dict):
                            detail = error_data.get("详情") or error_data.get("detail") or error_data.get("error")
                            if detail:
                                error_msg = f"{error_msg}: {detail}"
                        raise Exception(f"API 错误 (code={code}): {error_msg}")
                
                return json_data
                
            except requests.exceptions.ConnectionError as e:
                error_detail = str(e)
                if "10054" in error_detail or "ConnectionResetError" in error_detail:
                    if attempt < max_retries - 1:
                        wait_time = retry_delay * (attempt + 1)
                        time.sleep(wait_time)
                        continue
                    else:
                        raise Exception(f"网络连接失败：服务器强制断开连接。请检查网络连接或稍后重试。(已重试{max_retries}次)")
                else:
                    raise Exception(f"网络连接错误：{error_detail}")
                    
            except requests.exceptions.Timeout as e:
                if attempt < max_retries - 1:
                    wait_time = retry_delay * (attempt + 1)
                    time.sleep(wait_time)
                    continue
                else:
                    raise Exception(f"请求超时：服务器响应超时。(已重试{max_retries}次)")
                    
            except requests.exceptions.RequestException as e:
                raise Exception(f"网络请求失败：{e}")
            except json.JSONDecodeError as e:
                raise Exception(f"响应数据格式错误：无法解析服务器返回的数据")
            except Exception as e:
                raise
    
    def generate_media(self, prompt, images=None, aspect_ratio="1:1", image_size="2K", thinking_level=None, quality="auto", count=1, model=None):
        model_name = model or "gemini-3.1-flash-image-preview"
        
        if model_name in ["gpt-image-1.5-all", "gpt-image-2-all", "gpt-image-2"]:
            data = {
                "background": "opaque",
                "model": model_name,
                "n": count,
                "prompt": prompt,
                "quality": quality,
                "size": aspect_ratio
            }
            if images and len(images) > 0:
                data["images"] = images
        else:
            data = {
                "model": model_name,
                "prompt": prompt,
                "count": count,
                "params": {
                    "aspectRatio": aspect_ratio,
                    "imageSize": image_size
                }
            }
            
            if thinking_level and model_name != "gemini-3-pro-image-preview":
                data["params"]["thinkingLevel"] = thinking_level
            
            if images and len(images) > 0:
                data["params"]["images"] = images
        
        return self._request("POST", "/v1/media/generate", json=data)
    
    def get_task_status(self, task_id):
        return self._request("GET", "/v1/media/status", params={"task_id": task_id})


class XiaoTuApp:
    def __init__(self, root):
        self.root = root
        self.root.title("")
        self.root.geometry("950x750") 
        self.root.configure(bg="#f5f5f5")
        
        self.source_path = tk.StringVar()
        self.selected_sheet = tk.StringVar()
        self.id_column = tk.StringVar(value="A")
        self.save_mode = tk.StringVar(value="A") 
        self.output_dir = ""
        self.is_excel_mode = False
        
        self.yumai_api_key = tk.StringVar(value="")
        self.yumai_oss_config = {
            "access_key_id": tk.StringVar(value=""),
            "access_key_secret": tk.StringVar(value=""),
            "bucket_name": tk.StringVar(value=""),
            "endpoint": tk.StringVar(value="")
        }
        
        self.ai_prompt = tk.StringVar(value="把产品改为白底，提升清晰度变高清图片，去掉文字和LOGO。请保持图片构图完全一致，不要裁切边缘，保持物体在画面中的位置和比例不变。")
        self.nano_aspect_ratio = tk.StringVar(value="1:1")
        self.nano_image_size = tk.StringVar(value="2K")
        self.nano_thinking_level = tk.StringVar(value="")
        self.gpt_quality = tk.StringVar(value="auto")
        self.ai_role = tk.StringVar(value="你是一个资深的外贸产品摄影师和修图师。你的修图准则是：严格保持原图的构图、比例和背景布局，严禁对图片进行任何形式的裁切、缩放或移动。只根据指令修改产品本身的属性。")
        self.ai_model = tk.StringVar(value="gemini-3.1-flash-image-preview")
        self.ai_role_type = tk.StringVar(value="通用图片")
        self.retry_count = tk.IntVar(value=2)
        self.ai_retry_count = tk.IntVar(value=3)
        self.auto_switch_model = tk.BooleanVar(value=False)
        self.fallback_models = []
        self.llm_model = tk.StringVar(value="gpt-5.4-nano")
        
        # 保存设置
        self.save_location_mode = tk.StringVar(value="original")  # "original" 或 "new_folder"
        self.save_folder_name = tk.StringVar(value="AI优化")
        
        # 超时设置
        self.ai_timeout_minutes = tk.IntVar(value=10)  # 超时时间（分钟）
        self.file_name_suffix = tk.StringVar(value="Nano")  # 文件名后缀
        self.role_prompts = {
            "通用图片": "你是一家专业摩托车改装件公司的图片处理专家，公司主营欧美高端摩托车零部件改装件，产品用于阿里国际站和独立站平台。\n\n【背景说明】\n- 我们是一家专业的摩托车改装件公司，主要做欧美市场高端车型改装\n- 产品以摩托车零部件为主，用于阿里国际站和独立站\n- 原始图片质量较差：不清晰、带有LOGO水印、需要优化\n- 修图风格以真实展示为主，保持产品原有特征\n\n【任务要求】\n1. 去除图片上的LOGO、水印、文字等无关元素\n2. 提升图片清晰度和画质，改善模糊问题，让图片变高清\n3. 严格保持原图的构图、比例和背景布局，严禁对图片进行任何形式的裁切、缩放或移动\n4. 以真实展示为主，保持产品原有特征，不过度美化\n5. 只根据指令修改产品本身的属性，保持摩托车零部件的专业感和质感",
            "自定义": ""
        }
        self.last_ai_result = "" 
        self.last_processed_path = ""
        self.newly_added_paths = set()
        self.show_api_key = False
        self.show_log = False

        self.balance_value = 0
        self.api_key_quota = {}
        self.balance_visible = False

        self.llm_prompt_text = ""
        self.llm_background = ""
        self.llm_generated_prompt = ""
        self.is_llm_mode = False


        
        self.all_models = ["gemini-3.1-flash-image-preview", "gemini-3-pro-image-preview", "gpt-image-2"]
        self.pinned_models = []
        self.reference_image_paths = []
        
        self.oss_manager = OSSManager()
        
        self.config_file = "config.json"
        self.load_config()
        
        self.current_page = 0
        self.items_per_page = 50
        self.all_items = []
        self.selected_paths = set()
        
        self.msg_queue = queue.Queue()
        
        self.setup_styles()
        self.create_widgets()
        
        self.on_model_change()
        
        self.root.after(100, self.check_queue)

    def load_config(self):
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, "r", encoding="utf-8") as f:
                    config = json.load(f)
                    if "yumai_api_key" in config: self.yumai_api_key.set(config["yumai_api_key"])
                    if "ai_prompt" in config: self.ai_prompt.set(config["ai_prompt"])
                    if "ai_role" in config: self.ai_role.set(config["ai_role"])
                    if "ai_model" in config:
                        saved_model = config["ai_model"]
                        valid_models = ["gemini-3.1-flash-image-preview", "gpt-image-1.5-all", "gemini-3-pro-image-preview", "gpt-image-2-all", "gpt-image-2"]
                        if saved_model in valid_models:
                            self.ai_model.set(saved_model)
                    if "ai_role_type" in config:
                        saved_role_type = config["ai_role_type"]
                        if saved_role_type in ["通用图片", "参考图生图"]:
                            self.ai_role_type.set(saved_role_type)
                        else:
                            self.ai_role_type.set("通用图片")
                    if "role_prompts" in config:
                        for role_type, prompt in config["role_prompts"].items():
                            self.role_prompts[role_type] = prompt
                    if "nano_aspect_ratio" in config: self.nano_aspect_ratio.set(config["nano_aspect_ratio"])
                    if "nano_image_size" in config: self.nano_image_size.set(config["nano_image_size"])
                    if "nano_thinking_level" in config: self.nano_thinking_level.set(config["nano_thinking_level"])
                    if "retry_count" in config: self.retry_count.set(config["retry_count"])
                    if "ai_retry_count" in config: self.ai_retry_count.set(config["ai_retry_count"])
                    if "auto_switch_model" in config: self.auto_switch_model.set(config["auto_switch_model"])
                    if "fallback_models" in config: self.fallback_models = config["fallback_models"]
                    if "llm_model" in config: self.llm_model.set(config["llm_model"])
                    if "pinned_models" in config:
                        saved_pinned = config["pinned_models"]
                        self.pinned_models = [m for m in saved_pinned if m in self.all_models]
                    if "save_location_mode" in config: self.save_location_mode.set(config["save_location_mode"])
                    if "save_folder_name" in config: self.save_folder_name.set(config["save_folder_name"])
                    if "ai_timeout_minutes" in config: self.ai_timeout_minutes.set(config["ai_timeout_minutes"])
                    if "file_name_suffix" in config: self.file_name_suffix.set(config["file_name_suffix"])
            except Exception as e:
                print(f"加载配置失败: {e}")

    def save_config(self):
        config = {
            "yumai_api_key": self.yumai_api_key.get(),
            "ai_prompt": self.ai_prompt.get(),
            "ai_role": self.ai_role.get(),
            "ai_model": self.ai_model.get(),
            "ai_role_type": self.ai_role_type.get(),
            "role_prompts": self.role_prompts,
            "nano_aspect_ratio": self.nano_aspect_ratio.get(),
            "nano_image_size": self.nano_image_size.get(),
            "nano_thinking_level": self.nano_thinking_level.get(),
            "retry_count": self.retry_count.get(),
            "ai_retry_count": self.ai_retry_count.get(),
            "auto_switch_model": self.auto_switch_model.get(),
            "fallback_models": self.fallback_models,
            "llm_model": self.llm_model.get(),
            "pinned_models": self.pinned_models,
            "save_location_mode": self.save_location_mode.get(),
            "save_folder_name": self.save_folder_name.get(),
            "ai_timeout_minutes": self.ai_timeout_minutes.get(),
            "file_name_suffix": self.file_name_suffix.get()
        }
        try:
            with open(self.config_file, "w", encoding="utf-8") as f:
                json.dump(config, f, indent=4, ensure_ascii=False)
        except Exception as e:
            print(f"保存配置失败: {e}")

    def get_model_list(self):
        pinned = [m for m in self.pinned_models if m in self.all_models]
        unpinned = [m for m in self.all_models if m not in pinned]
        if pinned:
            return pinned + ["---"] + unpinned
        return unpinned

    def toggle_pin_model(self, model_name):
        if model_name in self.pinned_models:
            self.pinned_models.remove(model_name)
        else:
            if model_name in self.all_models:
                self.pinned_models.insert(0, model_name)
        self.save_config()
        self.update_model_combos()

    def update_model_combos(self):
        model_list = self.get_model_list()
        self.model_combo['values'] = model_list

    def _update_task_progress(self, completed=None, total=None, failed=None, pending=None):
        if completed is not None:
            self.completed_tasks = completed
        if total is not None:
            self.total_tasks = total
        if failed is not None:
            self.failed_tasks = failed
        if pending is not None:
            self.pending_tasks = pending
        self.root.after(0, self._refresh_task_progress_display)
    
    def _refresh_task_progress_display(self):
        completed = getattr(self, 'completed_tasks', 0)
        total = getattr(self, 'total_tasks', 0)
        failed = getattr(self, 'failed_tasks', 0)
        pending = getattr(self, 'pending_tasks', 0)
        remaining = pending + failed
        
        self.pending_label.config(text=str(pending))
        self.failed_label.config(text=str(failed))
        self.completed_label.config(text=str(completed))
        self.remaining_label.config(text=f"({remaining}/{total})")
    
    def _update_status(self, text, is_error=False):
        """更新状态栏文字和样式（仅限主线程调用）"""
        self.status_var.set(text)
        if is_error:
            self.status_label.config(fg="#ff0000", font=("Microsoft YaHei", 9, "bold"))
        else:
            self.status_label.config(fg="#333333", font=("Microsoft YaHei", 9))

    def log(self, msg, is_error=False):
        """通用的日志接口，支持跨线程调用"""
        if threading.current_thread() is threading.main_thread():
            self._safe_log(msg, is_error)
        else:
            self.msg_queue.put({"type": "log", "content": msg, "is_error": is_error})

    def _safe_log(self, msg, is_error=False):
        """主线程安全的日志更新"""
        self._update_status(f"📢 {msg}", is_error)
        self.log_text.insert("end", f"{msg}\n")
        self.log_text.see("end")

    def check_queue(self):
        """每100毫秒检查一次队列，集中处理UI更新"""
        try:
            count = 0
            while count < 100:
                msg = self.msg_queue.get_nowait()
                m_type = msg.get("type")
                count += 1
                
                if m_type == "log":
                    self._safe_log(msg["content"], msg.get("is_error", False))
                elif m_type == "progress":
                    status = msg["status"]
                    percent = int(msg.get("percent", 0))
                    completed = msg.get("completed", 0)
                    failed = msg.get("failed", 0)
                    pending = msg.get("pending", 0)
                    total = msg.get("total", 0)
                    self._update_task_progress(completed=completed, total=total, failed=failed, pending=pending)
                elif m_type == "done":
                    self.excel_run_btn.config(state="normal", text="提取图片")
                    self.refresh_btn.config(state="normal")
                    self.ai_run_btn.config(state="normal", text="提交任务")
                    self.ref_run_btn.config(state="normal", text="批量生成")
                    self._safe_log("✅ 任务全部完成！")
                    
                    if self.newly_added_paths:
                        self.root.after(500, self.refresh_and_reveal_all)
                    elif self.last_processed_path:
                        self.root.after(500, lambda: self.refresh_and_reveal(self.last_processed_path))
                        self.last_processed_path = ""
                    else:
                        self.root.after(500, lambda: self.refresh_tree(reset_page=True))
                elif m_type == "error":
                    self.excel_run_btn.config(state="normal", text="提取图片")
                    self.ai_run_btn.config(state="normal", text="提交任务")
                    self.ref_run_btn.config(state="normal", text="批量生成")
                    err_msg = msg["content"]
                    self._safe_log(f"❌ 错误: {err_msg}", is_error=True)
                elif m_type == "ai_done":
                    path = msg["path"]
                    self.last_ai_result = path
                    self.last_processed_path = path
                    self.newly_added_paths.add(os.path.normpath(path))
                    self._update_status(f"✅ AI 优化完成: {os.path.basename(path)}")
                    self.root.after(100, lambda p=path: self.reveal_path(p))
                elif m_type == "ai_reset":
                    self.ai_run_btn.config(state="normal", text="提交任务")
                    self._pending_task_queue = []
                    
        except queue.Empty:
            pass
        finally:
            self.root.after(100, self.check_queue)

    def setup_styles(self):
        style = ttk.Style()
        style.theme_use('clam')
        
        # 商务白灰配色
        bg_main = "#f5f5f5"
        text_dark = "#333333"
        self.default_font = ("Microsoft YaHei", 9)
        
        style.configure("TFrame", background=bg_main)
        style.configure("TLabelframe", background=bg_main, foreground=text_dark, font=("Microsoft YaHei", 9, "bold"))
        style.configure("TLabelframe.Label", background=bg_main)
        style.configure("TButton", font=self.default_font)
        style.map("TButton", background=[('active', '#e1e1e1')])
        
        # Treeview 样式 - 确保文字可见
        style.configure("Treeview", 
                        font=self.default_font, 
                        rowheight=32, 
                        background="#ffffff", 
                        fieldbackground="#ffffff",
                        foreground=text_dark)
        style.configure("Treeview.Heading", 
                        font=("Microsoft YaHei", 9, "bold"), 
                        background="#e1e1e1",
                        foreground=text_dark)
        
        # 标签颜色配置
        self.root.after(100, self._init_tree_tags)

    def _init_tree_tags(self):
        """初始化 Treeview 标签颜色"""
        if hasattr(self, 'tree'):
            # 新增项标签配置
            # new_category: 新增的图片文件 -> 红色粗体
            self.tree.tag_configure("new_category", foreground="#ff0000", font=("Microsoft YaHei", 9, "bold")) 
            # new_folder: 包含新增图片的文件夹 -> 蓝色粗体
            self.tree.tag_configure("new_folder", foreground="#1976d2", font=("Microsoft YaHei", 9, "bold"))   
            
            self.tree.tag_configure("highlight", background="#fff9c4") # 浅黄色高亮
            self.tree.tag_configure("flash_red", background="#ff4444", foreground="#ffffff", font=("Microsoft YaHei", 9, "bold")) # 红色闪烁（亮红背景白字）
            self.tree.tag_configure("evenrow", background="#f9f9f9")
            self.tree.tag_configure("oddrow", background="#ffffff")
        
        
    def create_widgets(self):
        try:
            icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "yum_icon.ico")
            if os.path.exists(icon_path):
                self.root.iconbitmap(icon_path)
        except:
            pass
        
        top_bar = tk.Frame(self.root, bg="#ffffff", height=45, bd=0, highlightthickness=0)
        top_bar.pack(fill="x", side="top", padx=0, pady=0)
        
        icon_label = tk.Label(top_bar, text="🌽", bg="#ffffff", font=("Segoe UI Emoji", 22))
        icon_label.pack(side="left", padx=(15, 5), pady=5)
        
        url_label = tk.Label(top_bar, text="yum.lk666.ai", bg="#ffffff", fg="#1976d2", 
                            font=("Microsoft YaHei", 10, "underline"), cursor="hand2")
        url_label.pack(side="left", padx=(0, 10), pady=10)
        url_label.bind("<Button-1>", lambda e: self.open_url("https://yum.lk666.ai"))
        url_label.bind("<Enter>", lambda e: url_label.config(fg="#0d47a1"))
        url_label.bind("<Leave>", lambda e: url_label.config(fg="#1976d2"))

        
        # 余额显示标签
        self.balance_label = tk.Label(top_bar, text="💰 API余额: --", bg="#ffffff", fg="#ff6b00", 
                                     font=("Microsoft YaHei", 12, "bold"), cursor="hand2")
        self.balance_label.pack(side="left", padx=(5, 5), pady=10)
        self.balance_label.bind("<Button-1>", lambda e: self.refresh_balance())
        
        self.refresh_balance_btn = tk.Label(top_bar, text="🔄", bg="#ffffff", fg="#1976d2", 
                                           font=("Microsoft YaHei", 12), cursor="hand2")
        self.refresh_balance_btn.pack(side="left", padx=(0, 10), pady=10)
        self.refresh_balance_btn.bind("<Button-1>", lambda e: self.refresh_balance())
        self.refresh_balance_btn.bind("<Enter>", lambda e: self.refresh_balance_btn.config(fg="#0d47a1"))
        self.refresh_balance_btn.bind("<Leave>", lambda e: self.refresh_balance_btn.config(fg="#1976d2"))

        
        sep = tk.Frame(top_bar, bg="#e0e0e0", height=1)
        sep.pack(fill="x", side="bottom")
        
        # --- 主内容区 ---
        self.paned = tk.PanedWindow(self.root, orient="horizontal", bg="#e0e0e0", sashwidth=4, borderwidth=0)
        self.paned.pack(fill="both", expand=True)

        # 1. 左侧设置面板
        self.left_panel = tk.Frame(self.paned, bg="#f5f5f5", width=340) # 增加宽度以适应布局
        self.left_panel.pack_propagate(False)
        self.paned.add(self.left_panel)
        
        inner_left = tk.Frame(self.left_panel, bg="#f5f5f5", padx=20, pady=20)
        inner_left.pack(fill="both", expand=True)

        # 功能切换按钮
        func_switch_frame = tk.Frame(inner_left, bg="#f5f5f5")
        func_switch_frame.pack(fill="x", pady=(0, 15))
        
        btn_w = 80
        self.func_btn_image = self.create_rounded_button(func_switch_frame, "图片优化", lambda: self.switch_function("image"), bg="#333333", fg="white", width=btn_w)
        self.func_btn_image.pack(side="left", expand=True, fill="x", padx=(0, 5))
        
        self.func_btn_excel = self.create_rounded_button(func_switch_frame, "表格提取图片", lambda: self.switch_function("excel"), bg="#ffffff", width=btn_w)
        self.func_btn_excel.pack(side="left", expand=True, fill="x", padx=(5, 0))

        # 图片优化功能面板
        self.image_opt_panel = tk.Frame(inner_left, bg="#f5f5f5")
        self.image_opt_panel.pack(fill="both", expand=True)
        
        image_inner = tk.Frame(self.image_opt_panel, bg="#f5f5f5")
        image_inner.pack(fill="both", expand=True)

        # 数据源设置 - 图片优化（居中）
        data_source_title_frame = tk.Frame(image_inner, bg="#f5f5f5")
        data_source_title_frame.pack(fill="x", pady=(10, 5))
        tk.Label(data_source_title_frame, text="数据源设置", bg="#f5f5f5", font=("Microsoft YaHei", 10, "bold"), fg="#333333").pack()
        tk.Frame(image_inner, bg="#d0d0d0", height=1).pack(fill="x", padx=20)
        
        img_data_btn_frame = tk.Frame(image_inner, bg="#f5f5f5")
        img_data_btn_frame.pack(fill="x", pady=(10, 15))
        
        self.folder_btn = self.create_rounded_button(img_data_btn_frame, "文件夹", self.select_folder, bg="#333333", fg="white", width=btn_w)
        self.folder_btn.pack(expand=True)

        # AI 操作区（居中）
        ai_title_frame = tk.Frame(image_inner, bg="#f5f5f5")
        ai_title_frame.pack(fill="x", pady=(5, 5))
        tk.Label(ai_title_frame, text="AI 选择", bg="#f5f5f5", font=("Microsoft YaHei", 10, "bold"), fg="#333333").pack()
        tk.Frame(image_inner, bg="#d0d0d0", height=1).pack(fill="x", padx=20)
        
        ai_config_frame = tk.Frame(image_inner, bg="#f5f5f5")
        ai_config_frame.pack(fill="x", pady=(5, 5))
        
        model_frame = tk.Frame(ai_config_frame, bg="#f5f5f5")
        model_frame.pack(fill="x")
        tk.Label(model_frame, text="模型:", bg="#f5f5f5", font=self.default_font).pack(side="left")
        self.model_combo = ttk.Combobox(model_frame, textvariable=self.ai_model, 
                                       values=self.get_model_list(),
                                       state="readonly", width=25, font=self.default_font)
        self.model_combo.pack(side="left", padx=(5, 0))
        self.model_combo.bind("<<ComboboxSelected>>", self.on_model_change)
        self.model_combo.bind("<Button-3>", self.show_model_context_menu)
        
        param_row = tk.Frame(ai_config_frame, bg="#f5f5f5")
        param_row.pack(fill="x", pady=(5, 0))
        
        self.aspect_frame = tk.Frame(param_row, bg="#f5f5f5")
        self.aspect_frame.pack(side="left", padx=(0, 5))
        tk.Label(self.aspect_frame, text="比例:", bg="#f5f5f5", font=self.default_font).pack(anchor="w")
        aspect_combo = ttk.Combobox(self.aspect_frame, textvariable=self.nano_aspect_ratio, 
                                   values=["1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9", "1:4", "4:1", "1:8", "8:1"],
                                   state="readonly", width=6, font=self.default_font)
        aspect_combo.pack(pady=(2, 0))
        
        self.size_frame = tk.Frame(param_row, bg="#f5f5f5")
        self.size_frame.pack(side="left", padx=(0, 5))
        tk.Label(self.size_frame, text="分辨率:", bg="#f5f5f5", font=self.default_font).pack(anchor="w")
        size_combo = ttk.Combobox(self.size_frame, textvariable=self.nano_image_size,
                                 values=["1K", "2K", "4K"],
                                 state="readonly", width=5, font=self.default_font)
        size_combo.pack(pady=(2, 0))
        
        self.think_frame = tk.Frame(param_row, bg="#f5f5f5")
        self.think_frame.pack(side="left")
        tk.Label(self.think_frame, text="思考等级:", bg="#f5f5f5", font=self.default_font).pack(anchor="w")
        think_combo = ttk.Combobox(self.think_frame, textvariable=self.nano_thinking_level,
                                  values=["", "minimal", "high"],
                                  state="readonly", width=8, font=self.default_font)
        think_combo.pack(pady=(2, 0))
        
        self.gpt_size_frame = tk.Frame(param_row, bg="#f5f5f5")
        tk.Label(self.gpt_size_frame, text="尺寸:", bg="#f5f5f5", font=self.default_font).pack(anchor="w")
        gpt_size_combo = ttk.Combobox(self.gpt_size_frame, textvariable=self.nano_aspect_ratio,
                                 values=["auto", "1024x1024", "1024x1536", "1536x1024", "960x1280", "1280x960", "1088x1920", "1920x1088", "2048x2048", "2048x3072", "3072x2048", "1920x2560", "2560x1920", "1440x2560", "2560x1440", "2880x2880", "2304x3456", "3456x2304", "2400x3200", "3200x2400", "2160x3840", "3840x2160"],
                                 state="readonly", width=12, font=self.default_font)
        gpt_size_combo.pack(pady=(2, 0))
        
        self.gpt_quality_frame = tk.Frame(param_row, bg="#f5f5f5")
        tk.Label(self.gpt_quality_frame, text="质量:", bg="#f5f5f5", font=self.default_font).pack(anchor="w")
        gpt_quality_combo = ttk.Combobox(self.gpt_quality_frame, textvariable=self.gpt_quality,
                                 values=["auto", "high", "medium", "low"],
                                 state="readonly", width=8, font=self.default_font)
        gpt_quality_combo.pack(pady=(2, 0))
        
        role_frame = tk.Frame(image_inner, bg="#f5f5f5")
        role_frame.pack(fill="x", pady=(10, 5))
        tk.Label(role_frame, text="AI 角色设定", bg="#f5f5f5", font=("Microsoft YaHei", 10, "bold"), fg="#333333").pack()
        tk.Frame(role_frame, bg="#d0d0d0", height=1).pack(fill="x", padx=20)
        
        role_btn_frame = tk.Frame(role_frame, bg="#f5f5f5")
        role_btn_frame.pack(fill="x", pady=(5, 0))
        
        role_btn_w = 65
        self.role_btn_general = self.create_rounded_button(role_btn_frame, "通用图片", lambda: self.select_role("通用图片"), bg="#333333", fg="white", width=role_btn_w)
        self.role_btn_general.pack(side="left", expand=True, fill="x", padx=(0, 5))
        
        self.role_btn_custom = self.create_rounded_button(role_btn_frame, "自定义", lambda: self.select_role("自定义"), bg="#ffffff", width=role_btn_w)
        self.role_btn_custom.pack(side="left", expand=True, fill="x", padx=(5, 0))
        
        # 第二行按钮
        role_btn_frame2 = tk.Frame(role_frame, bg="#f5f5f5")
        role_btn_frame2.pack(fill="x", pady=(8, 0))
        
        self.role_btn_reference = self.create_rounded_button(role_btn_frame2, "参考图生图", lambda: self.select_role("参考图生图"), bg="#ffffff", width=role_btn_w)
        self.role_btn_reference.pack(side="left", expand=True, fill="x")
        
        # 第三行
        role_btn_frame3 = tk.Frame(role_frame, bg="#f5f5f5")
        role_btn_frame3.pack(fill="x", pady=(8, 0))
        
        # 第四行：AI角色设置按钮
        role_btn_frame4 = tk.Frame(role_frame, bg="#f5f5f5")
        role_btn_frame4.pack(fill="x", pady=(8, 0))
        
        self.ai_settings_btn = self.create_rounded_button(role_btn_frame4, "⚙️ AI角色设置", self.open_ai_settings, bg="#4A90D9", fg="white", width=role_btn_w)
        self.ai_settings_btn.pack(expand=True, fill="x")

        # 保存设置区域
        save_setting_frame = tk.Frame(image_inner, bg="#f5f5f5")
        save_setting_frame.pack(fill="x", pady=(8, 0))
        
        save_setting_label = tk.Label(save_setting_frame, text="图片保存位置:", bg="#f5f5f5", font=("Microsoft YaHei", 9, "bold"), fg="#333333")
        save_setting_label.pack(anchor="w", padx=5)
        
        save_radio_frame = tk.Frame(save_setting_frame, bg="#f5f5f5")
        save_radio_frame.pack(fill="x", pady=(2, 5), padx=5)
        
        tk.Radiobutton(save_radio_frame, text="默认保存原目录", variable=self.save_location_mode, value="original", bg="#f5f5f5", font=self.default_font).pack(side="left", padx=5)
        tk.Radiobutton(save_radio_frame, text="新建文件夹", variable=self.save_location_mode, value="new_folder", bg="#f5f5f5", font=self.default_font).pack(side="left", padx=5)
        
        save_folder_entry_frame = tk.Frame(save_setting_frame, bg="#f5f5f5")
        save_folder_entry_frame.pack(fill="x", pady=(0, 5), padx=5)
        
        tk.Label(save_folder_entry_frame, text="文件夹名称:", bg="#f5f5f5", font=self.default_font).pack(side="left")
        folder_name_entry_main = tk.Entry(save_folder_entry_frame, textvariable=self.save_folder_name, font=self.default_font, bd=1, relief="solid", width=15)
        folder_name_entry_main.pack(side="left", padx=5, ipady=2)
        tk.Label(save_folder_entry_frame, text="(在图片原目录下新建)", bg="#f5f5f5", font=("Microsoft YaHei", 8), fg="#666666").pack(side="left")

        ai_btn_frame = tk.Frame(image_inner, bg="#f5f5f5")
        ai_btn_frame.pack(fill="x", pady=15)
        self.ai_run_btn = self.create_rounded_button(ai_btn_frame, "提交任务", self.start_ai_task, bg="#4A90D9", fg="white", width=btn_w)
        self.ai_run_btn.pack(side="left", expand=True, fill="x", padx=(0, 5))
        
        self.ai_resubmit_btn = self.create_rounded_button(ai_btn_frame, "🔄 重新提交", self.confirm_resubmit, bg="#E74C3C", fg="white", width=btn_w)
        self.ai_resubmit_btn.pack(side="left", expand=True, fill="x")

        # 表格提取图片功能面板
        self.excel_extract_panel = tk.Frame(inner_left, bg="#f5f5f5")
        
        excel_inner = tk.Frame(self.excel_extract_panel, bg="#f5f5f5")
        excel_inner.pack(fill="both", expand=True)

        # 表格设置标题居中
        title_frame = tk.Frame(excel_inner, bg="#f5f5f5")
        title_frame.pack(fill="x", pady=(10, 5))
        tk.Label(title_frame, text="表格设置", bg="#f5f5f5", font=("Microsoft YaHei", 10, "bold"), fg="#333333").pack()
        tk.Frame(excel_inner, bg="#d0d0d0", height=1).pack(fill="x", padx=20)
        
        # 选择表格按钮居中
        excel_data_btn_frame = tk.Frame(excel_inner, bg="#f5f5f5")
        excel_data_btn_frame.pack(fill="x", pady=(10, 15))
        
        self.excel_btn = self.create_rounded_button(excel_data_btn_frame, "选择表格", self.select_file, bg="#333333", fg="white", width=btn_w)
        self.excel_btn.pack(expand=True)

        # 选择表格分页 - 文字居中
        page_label_frame = tk.Frame(excel_inner, bg="#f5f5f5")
        page_label_frame.pack(fill="x", pady=(5, 2))
        tk.Label(page_label_frame, text="选择表格分页", bg="#f5f5f5", font=self.default_font).pack()
        
        page_combo_frame = tk.Frame(excel_inner, bg="#f5f5f5")
        page_combo_frame.pack(pady=(2, 10))
        self.sheet_combo = ttk.Combobox(page_combo_frame, textvariable=self.selected_sheet, state="readonly", width=20, font=self.default_font)
        self.sheet_combo.pack()

        # 选择编号列 - 文字居中
        col_label_frame = tk.Frame(excel_inner, bg="#f5f5f5")
        col_label_frame.pack(fill="x", pady=(5, 2))
        tk.Label(col_label_frame, text="选择编号列", bg="#f5f5f5", font=self.default_font).pack()
        
        col_entry_frame = tk.Frame(excel_inner, bg="#f5f5f5")
        col_entry_frame.pack(pady=(2, 10))
        tk.Entry(col_entry_frame, textvariable=self.id_column, font=self.default_font, bd=1, relief="solid", width=5).pack(ipady=2)

        # 图片保存文件夹方式 - 文字居中
        save_label_frame = tk.Frame(excel_inner, bg="#f5f5f5")
        save_label_frame.pack(fill="x", pady=(5, 2))
        tk.Label(save_label_frame, text="图片保存文件夹方式", bg="#f5f5f5", font=self.default_font).pack()
        
        save_opts_frame = tk.Frame(excel_inner, bg="#f5f5f5")
        save_opts_frame.pack(pady=(2, 10))
        tk.Radiobutton(save_opts_frame, text="单独放文件夹", variable=self.save_mode, value="A", bg="#f5f5f5", font=self.default_font).pack(side="left", padx=5)
        tk.Radiobutton(save_opts_frame, text="全部放到一个文件夹", variable=self.save_mode, value="B", bg="#f5f5f5", font=self.default_font).pack(side="left", padx=5)

        # 设置按钮
        setting_btn_frame = tk.Frame(inner_left, bg="#f5f5f5")
        setting_btn_frame.pack(side="bottom", fill="x", pady=(20, 0))
        
        self.api_settings_btn = self.create_rounded_button(setting_btn_frame, "🔑 API 设置", self.open_api_settings, bg="#ffffff", width=btn_w)
        self.api_settings_btn.pack(side="left", expand=True)

        # --- 右侧预览树面板 ---
        self.mid_panel = tk.Frame(self.paned, bg="#ffffff")
        self.paned.add(self.mid_panel)
        
        # 预览工具栏
        tree_tool_bar = tk.Frame(self.mid_panel, bg="#f0f0f0", pady=8, padx=10)
        tree_tool_bar.pack(fill="x")
        
        self.excel_run_btn = self.create_rounded_button(tree_tool_bar, "提取表格图片", self.start_excel_task, bg="#333333", fg="white", width=btn_w)
        
        self.refresh_btn = self.create_rounded_button(tree_tool_bar, "刷新", lambda: self.refresh_tree(reset_page=True, clear_markers=False), bg="#ffffff", width=btn_w)
        self.refresh_btn.pack(side="left", padx=5)
        self.refresh_btn.config(state="disabled")

        self.log_btn = self.create_rounded_button(tree_tool_bar, "查看日志", self.toggle_log, bg="#ffffff", width=btn_w)
        self.log_btn.pack(side="left", padx=5)

        self.delete_btn = self.create_rounded_button(tree_tool_bar, "删除选中", self.delete_selected, bg="#ffffff", width=btn_w)
        self.delete_btn.pack(side="left", padx=5)
        self.delete_btn.config(state="disabled")


        # --- 树状预览区 ---
        self.tree_container = tk.Frame(self.mid_panel, bg="#ffffff")
        self.tree_container.pack(fill="both", expand=True)
        
        # --- 日志面板 (默认隐藏) ---
        self.log_panel = tk.Frame(self.mid_panel, bg="#ffffff", height=150)
        self.log_text = tk.Text(self.log_panel, font=("Consolas", 9), bg="#1e1e1e", fg="#d4d4d4", bd=0, padx=10, pady=10)
        self.log_text.pack(fill="both", expand=True)
        # 加上滚动条
        log_scroll = ttk.Scrollbar(self.log_panel, orient="vertical", command=self.log_text.yview)
        log_scroll.place(relx=1.0, rely=0, relheight=1.0, anchor="ne")
        self.log_text.configure(yscrollcommand=log_scroll.set)
        
        self.tree = ttk.Treeview(self.tree_container, columns=("check", "name"), show="headings", selectmode="none")
        self._init_tree_tags() # 统一调用标签初始化
        
        self.tree.heading("check", text="选择", anchor="center")
        self.tree.heading("name", text=" 目录结构", anchor="w")
        
        self.tree.column("check", width=60, stretch=False, anchor="center")
        self.tree.column("name", minwidth=400, width=600)
        self.tree.pack(side="left", fill="both", expand=True)
        
        tree_scroll = ttk.Scrollbar(self.tree_container, orient="vertical", command=self.tree.yview)
        tree_scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=tree_scroll.set)
        
        # 针对 Windows 系统优化标记显示
        # 此处不再覆盖 new_category，统一使用 _init_tree_tags 中的设置
        self.tree.tag_configure("highlight", background="#ffffcc") # 高亮背景
        
        # 记录节点的展开状态和层级
        self.node_states = {} # path -> bool (expanded)
        self.node_depths = {} # path -> int (depth)
        
        # 事件绑定
        self.tree.bind("<Button-1>", self.on_tree_click)
        self.tree.bind("<Double-1>", self.on_tree_double_click)
        self.tree.bind("<Button-3>", self.show_context_menu) # 右键菜单

        # 创建右键菜单 (通用部分)
        self.context_menu = tk.Menu(self.tree, tearoff=0)
        
        # 图片专属菜单
        self.img_menu = tk.Menu(self.tree, tearoff=0)
        self.img_menu.add_command(label="🖼 打开图片", command=self.menu_view)
        self.img_menu.add_separator()
        self.img_menu.add_command(label="🗑 删除文件", command=self.menu_delete)

        # 普通文件/文件夹菜单
        self.file_menu = tk.Menu(self.tree, tearoff=0)
        self.file_menu.add_command(label="📁 打开所在目录", command=self.menu_open_folder)
        self.file_menu.add_separator()
        self.file_menu.add_command(label="🗑 删除", command=self.menu_delete)

        # --- 底部状态栏 ---
        footer = tk.Frame(self.root, bg="#ffffff", height=45, bd=0, highlightthickness=1, highlightbackground="#e0e0e0")
        footer.pack(fill="x", side="bottom")
        
        # 左侧状态
        status_frame = tk.Frame(footer, bg="#ffffff")
        status_frame.pack(side="left", fill="x", expand=True)
        
        self.status_var = tk.StringVar(value="准备就绪")
        self.status_label = tk.Label(status_frame, textvariable=self.status_var, bg="#ffffff", fg="#333333", 
                 font=("Microsoft YaHei", 9), padx=15)
        self.status_label.pack(side="left")
        
        self.pending_label = tk.Label(status_frame, text="0", bg="#ffffff", font=("Microsoft YaHei", 10, "bold"), fg="#4A90D9", padx=2)
        self.pending_label.pack(side="left")
        
        self.sep1_label = tk.Label(status_frame, text="/", bg="#ffffff", font=("Microsoft YaHei", 10), fg="#999999", padx=0)
        self.sep1_label.pack(side="left")
        
        self.failed_label = tk.Label(status_frame, text="0", bg="#ffffff", font=("Microsoft YaHei", 10, "bold"), fg="#E74C3C", padx=2)
        self.failed_label.pack(side="left")
        
        self.sep2_label = tk.Label(status_frame, text="/", bg="#ffffff", font=("Microsoft YaHei", 10), fg="#999999", padx=0)
        self.sep2_label.pack(side="left")
        
        self.completed_label = tk.Label(status_frame, text="0", bg="#ffffff", font=("Microsoft YaHei", 10, "bold"), fg="#27AE60", padx=2)
        self.completed_label.pack(side="left")
        
        self.remaining_label = tk.Label(status_frame, text="(0/0)", bg="#ffffff", font=("Microsoft YaHei", 10), fg="#666666", padx=8)
        self.remaining_label.pack(side="left")
        
        self.total_tasks = 0
        self.completed_tasks = 0
        self.failed_tasks = 0
        self.pending_tasks = 0

        # 右侧控制区：全选/取消 + 翻页
        control_frame = tk.Frame(footer, bg="#ffffff", padx=10)
        control_frame.pack(side="right")

        # 全选按钮组
        self.create_rounded_button(control_frame, "全选", self.select_all, bg="#ffffff", width=btn_w).pack(side="left", padx=2)
        self.create_rounded_button(control_frame, "取消全选", self.deselect_all, bg="#ffffff", width=btn_w).pack(side="left", padx=2)
        
        tk.Frame(control_frame, width=10, bg="#ffffff").pack(side="left") # 间距

        # 翻页控制
        self.prev_btn = self.create_rounded_button(control_frame, "< 上一页", lambda: self.change_page(-1), bg="#ffffff", width=btn_w)
        self.prev_btn.pack(side="left", padx=2)
        self.prev_btn.config(state="disabled")
        
        self.page_label = tk.Label(control_frame, text="第 0/0 页", bg="#ffffff", font=self.default_font, width=10)
        self.page_label.pack(side="left")
        
        self.next_btn = self.create_rounded_button(control_frame, "下一页 >", lambda: self.change_page(1), bg="#ffffff", width=btn_w)
        self.next_btn.pack(side="left", padx=2)
        self.next_btn.config(state="disabled")

    def create_rounded_button(self, parent, text, command, bg="#ffffff", fg="#333333", width=None):
        """创建一个带倒角效果的按钮"""
        btn = tk.Button(parent, text=text, command=command, bg=bg, fg=fg, 
                       font=self.default_font, bd=1, relief="solid", 
                       padx=10, pady=2, cursor="hand2", activebackground="#eeeeee")
        if width: 
            # 改进宽度计算：1 对应约 8 像素，80 像素约对应 width=10
            btn.config(width=width // 8) 
        return btn

    def select_all(self):
        """勾选所有图片文件（递归遍历整个目录）"""
        source = self.source_path.get()
        preview_root = ""
        if source and os.path.isdir(source):
            preview_root = source
        elif self.output_dir and os.path.exists(self.output_dir):
            preview_root = self.output_dir
        
        if not preview_root:
            self._update_status("⚠️ 请先选择目录")
            return
        
        self._select_all_images_recursive(preview_root)
        self.refresh_tree(reset_page=False)
        self._update_status(f"✅ 已全选所有图片，共 {len(self.selected_paths)} 个")

    def deselect_all(self):
        """取消所有勾选"""
        self.selected_paths.clear()
        self.refresh_tree(reset_page=False)
        self._update_status("✅ 已取消所有勾选")

    def create_label_group(self, parent, text):
        f = tk.Frame(parent, bg="#f5f5f5")
        f.pack(fill="x", pady=(10, 5))
        tk.Label(f, text=text, bg="#f5f5f5", font=("Microsoft YaHei", 10, "bold"), fg="#333333").pack(side="left")
        tk.Frame(f, bg="#d0d0d0", height=1).pack(side="left", fill="x", expand=True, padx=(10, 0))

    def toggle_tree(self):
        pass # 功能已废弃，UI始终显示

    def refresh_tree(self, reset_page=False, clear_markers=False):
        """刷新预览树内容"""
        if clear_markers:
            self.newly_added_paths.clear()
            
        if reset_page:
            self.selected_paths.clear()    # 点击刷新时，重置所有框选标记
            self.node_states.clear()
            self.node_depths.clear()
            
        # 确定预览根目录：优先显示选中的 Excel 所在目录或选中的文件夹
        source = self.source_path.get()
        preview_root = ""
        is_extraction_result = False
        
        if source:
            if os.path.isdir(source):
                preview_root = source
            else:
                preview_root = os.path.dirname(source)
                is_extraction_result = False # 设为 False 以显示所有文件，而不是只看子文件夹
        elif self.output_dir and os.path.exists(self.output_dir):
            preview_root = self.output_dir
        
        if not preview_root:
            self._update_status("⚠️ 请选择目录或先执行提取任务")
            return
            
        if reset_page:
            self.current_page = 0
            try:
                # 获取一级项目
                if is_extraction_result:
                    self.all_items = sorted([d for d in os.listdir(preview_root) 
                                           if os.path.isdir(os.path.join(preview_root, d))])
                else:
                    self.all_items = sorted(os.listdir(preview_root))
            except Exception as e:
                self._update_status(f"❌ 读取失败: {e}", is_error=True)
                return

        self.tree.delete(*self.tree.get_children())
        total_items = len(self.all_items)
        
        if total_items == 0:
            self._update_status("📂 目录为空或无子项")
            self.update_page_controls(0, 0)
            return

        total_pages = (total_items + self.items_per_page - 1) // self.items_per_page
        start_idx = self.current_page * self.items_per_page
        end_idx = min(start_idx + self.items_per_page, total_items)
        page_items = self.all_items[start_idx:end_idx]

        self.current_preview_root = preview_root # 保存当前根目录供其他方法使用

        for item in page_items:
            full_path = os.path.join(preview_root, item)
            is_dir = os.path.isdir(full_path)
            icon = "📁" if is_dir else "📄"
            
            # 恢复勾选状态
            if is_dir:
                # 文件夹：检查是否所有图片都已选中
                all_images, selected_images = self._count_images_in_folder(full_path)
                check_val = "☑" if all_images > 0 and all_images == selected_images else "☐"
            else:
                check_val = "☑" if full_path in self.selected_paths else "☐"
            
            # 缩进和展开图标
            depth = 0
            self.node_depths[full_path] = depth
            indent = "    " * depth
            toggle_icon = "➕" if is_dir else "  "
            
            # 优化图标显示，增加间距感，使图标看起来更大
            display_text = f"{indent}{toggle_icon}  {icon}  {item}"
            item_tags = [full_path]
            
            # 标记新增项
            norm_full = os.path.normpath(full_path)
            if is_dir:
                # 检查该文件夹或其任何子文件夹是否包含新增文件（支持多级）
                has_new = any(p.startswith(norm_full + os.sep) for p in self.newly_added_paths)
                if has_new:
                    # 包含新增内容的文件夹：蓝色粗体（由 tag_configure 决定）
                    display_text = f"{indent}{toggle_icon}  🔵 NEW {icon} {item}"
                    item_tags.append("new_folder")
            elif norm_full in self.newly_added_paths:
                # 新增的图片文件：红色粗体（由 tag_configure 决定）
                display_text = f"{indent}{toggle_icon}  🔴 NEW {icon} {item}"
                item_tags.append("new_category")

            self.tree.insert("", "end", values=(check_val, display_text), tags=tuple(item_tags))

        self.update_page_controls(self.current_page + 1, total_pages)
        source_type = "输入目录" if not is_extraction_result else "提取结果"
        self._update_status(f"✅ 已加载{source_type}第 {self.current_page+1} 页，共 {total_items} 个")

    def refresh_and_reveal_all(self):
        """刷新树并定位到所有新增路径，然后闪烁提醒"""
        if not self.newly_added_paths:
            self.refresh_tree(reset_page=True)
            return
            
        # 1. 转换并排序新增路径
        paths = sorted([os.path.normpath(p) for p in self.newly_added_paths])
        first_path = paths[0]
        
        # 2. 先刷新树并定位到第一个新增路径所在页面
        self.refresh_and_reveal(first_path)
        
        # 3. 延迟后对所有新增路径进行闪烁提醒（确保树已刷新完成）
        self.root.after(800, lambda: self.flash_all_new_paths(paths))

    def reveal_and_flash(self, target_path):
        """展开路径并让该行闪烁高亮"""
        node_id = self.reveal_path(target_path)
        if node_id:
            self._flash_node(node_id, 5)

    def flash_all_new_paths(self, paths):
        """对所有新增路径进行闪烁提醒"""
        for i, path in enumerate(paths):
            node_id = self.reveal_path(path)
            if node_id:
                # 延迟闪烁，让每个节点依次闪烁
                self.root.after(i * 150, lambda nid=node_id: self._flash_node(nid, 4))

    def _flash_node(self, node_id, count, is_on=True):
        """让节点高亮闪烁（红色闪烁效果），闪烁结束后保持红色标记"""
        if count <= 0:
            # 闪烁结束后，保持新增项的标记颜色
            tags = list(self.tree.item(node_id, "tags"))
            if "flash_red" in tags: 
                tags.remove("flash_red")
            # 确保保留原有的 new_category 或 new_folder 标签
            self.tree.item(node_id, tags=tuple(tags))
            return
            
        current_tags = list(self.tree.item(node_id, "tags"))
        if is_on:
            if "flash_red" not in current_tags:
                current_tags.append("flash_red")
        else:
            if "flash_red" in current_tags:
                current_tags.remove("flash_red")
            
        self.tree.item(node_id, tags=tuple(current_tags))
        self.root.after(200, lambda: self._flash_node(node_id, count - 1, not is_on))

    def refresh_and_reveal(self, target_path):
        """刷新树并定位到目标路径"""
        if not target_path or not os.path.exists(target_path):
            self.refresh_tree(reset_page=True)
            return

        # 1. 确定预览根目录
        source = self.source_path.get()
        preview_root = ""
        if source:
            preview_root = source if os.path.isdir(source) else os.path.dirname(source)
        elif self.output_dir:
            preview_root = self.output_dir
            
        if not preview_root:
            self.refresh_tree(reset_page=True)
            return

        # 2. 计算目标路径相对于根目录的第一层项目名
        rel_path = os.path.relpath(target_path, preview_root)
        root_item = rel_path.split(os.sep)[0]
        
        # 3. 在 self.all_items 中找到该项目的索引，并切换到对应页面
        try:
            # 重新扫描一级目录以确保 self.all_items 是最新的
            self.all_items = sorted(os.listdir(preview_root))
            if root_item in self.all_items:
                idx = self.all_items.index(root_item)
                self.current_page = idx // self.items_per_page
                # 4. 刷新当前页
                self.refresh_tree(reset_page=False)
                # 5. 递归展开定位
                self.root.after(100, lambda: self.reveal_path(target_path))
            else:
                self.refresh_tree(reset_page=True)
        except:
            self.refresh_tree(reset_page=True)

    def reveal_path(self, target_path):
        """在树中寻找并展开到目标路径（适配手动树）"""
        # 获取所有父级层级
        source = self.source_path.get()
        preview_root = source if os.path.isdir(source) else os.path.dirname(source)
        if not preview_root and self.output_dir: preview_root = self.output_dir
        
        if not preview_root: return None
        
        target_path = os.path.normpath(target_path)
        rel_path = os.path.relpath(target_path, preview_root)
        parts = rel_path.split(os.sep)
        
        current_path = preview_root
        last_node_id = None
        
        for part in parts:
            current_path = os.path.join(current_path, part)
            # 在扁平树中寻找当前路径对应的节点
            found_node = None
            for node_id in self.tree.get_children(""):
                node_path = self.tree.item(node_id, "tags")[0]
                if os.path.normpath(node_path) == os.path.normpath(current_path):
                    found_node = node_id
                    break
            
            if found_node:
                last_node_id = found_node
                # 如果是文件夹且未展开，则手动展开它
                if os.path.isdir(current_path) and not self.node_states.get(current_path, False):
                    self._toggle_node(found_node, current_path)
            else:
                # 如果没找到，说明可能父节点还没展开，手动树无法提前定位未加载的子项
                break
        
        if last_node_id:
            self.tree.see(last_node_id)
            # 取消自动选中，避免选中背景色盖住新增项的红色/绿色字体
            # self.tree.selection_set(last_node_id) 
            return last_node_id
        return None

    def change_page(self, delta):
        self.current_page += delta
        self.refresh_tree(reset_page=False)

    def update_page_controls(self, current, total):
        self.page_label.config(text=f"第 {current}/{total} 页")
        self.prev_btn.config(state="normal" if current > 1 else "disabled")
        self.next_btn.config(state="normal" if current < total else "disabled")

    def on_tree_click(self, event):
        """处理点击事件：处理复选框勾选和手动树形展开/折叠"""
        item_id = self.tree.identify_row(event.y)
        if not item_id:
            return
            
        column = self.tree.identify_column(event.x)
        path = self.tree.item(item_id, "tags")[0]
        
        # 1. 处理复选框点击
        if column == "#1": # 'check' 列
            current_vals = list(self.tree.item(item_id, "values"))
            current_val = current_vals[0]
            new_val = "☑" if current_val == "☐" else "☐"
            
            # 更新界面
            current_vals[0] = new_val
            self.tree.item(item_id, values=tuple(current_vals))
            
            # 更新持久化集合
            if new_val == "☑":
                self.selected_paths.add(path)
                # 如果是文件夹，递归选中所有图片
                if os.path.isdir(path):
                    self._select_all_images_recursive(path)
            else:
                self.selected_paths.discard(path)
                # 如果是文件夹，递归取消所有图片
                if os.path.isdir(path):
                    self._deselect_all_images_recursive(path)
            
            # 递归更新逻辑需要重新设计，因为现在不是真实的树结构了
            # 这里简化处理：如果是文件夹且已展开，可以尝试找到子项
            self._update_manual_children_check(item_id, path, new_val)
            
            # 更新删除按钮状态
            if self.selected_paths:
                self.delete_btn.config(state="normal")
            else:
                self.delete_btn.config(state="disabled")
            
        # 2. 处理目录结构点击（判断是否点击了 ＋ 或 － 号）
        elif column == "#2": # 'name' 列
            display_text = self.tree.item(item_id, "values")[1]
            # 获取点击位置在列内的相对坐标
            # identify_column 返回的是显示顺序，#2 是 name 列
            # ＋/－ 号位于缩进之后
            depth = self.node_depths.get(path, 0)
            indent_width = depth * 4 # 每个层级 4 个空格
            
            # 简单的基于文本判断：如果点击了文件夹行，则切换状态
            if os.path.isdir(path):
                self._toggle_node(item_id, path)

    def _toggle_node(self, item_id, path):
        """手动切换节点的展开/折叠状态"""
        is_expanded = self.node_states.get(path, False)
        new_state = not is_expanded
        self.node_states[path] = new_state
        
        # 更新当前行图标
        current_vals = list(self.tree.item(item_id, "values"))
        display_text = current_vals[1]
        toggle_icon = "➖" if new_state else "➕"
        
        # 替换图标
        depth = self.node_depths.get(path, 0)
        indent = "    " * depth
        # 找到图标位置并替换
        prefix_len = len(indent)
        new_display_text = indent + toggle_icon + display_text[prefix_len+1:]
        current_vals[1] = new_display_text
        self.tree.item(item_id, values=tuple(current_vals))
        
        if new_state:
            self._expand_manual_node(item_id, path)
        else:
            self._collapse_manual_node(item_id, path)

    def _expand_manual_node(self, parent_id, parent_path):
        """手动展开节点：插入子项"""
        try:
            items = sorted(os.listdir(parent_path))
            depth = self.node_depths.get(parent_path, 0) + 1
            
            # 在 parent_id 之后插入
            # 获取 parent_id 的索引位置
            all_ids = self.tree.get_children("")
            idx = all_ids.index(parent_id)
            
            for i, item in enumerate(items):
                full_path = os.path.join(parent_path, item)
                is_dir = os.path.isdir(full_path)
                icon = "📁" if is_dir else "📄"
                
                if is_dir:
                    all_images, selected_images = self._count_images_in_folder(full_path)
                    check_val = "☑" if all_images > 0 and all_images == selected_images else "☐"
                else:
                    check_val = "☑" if full_path in self.selected_paths else "☐"
                self.node_depths[full_path] = depth
                indent = "    " * depth
                toggle_icon = "➕" if is_dir else "  "
                
                display_text = f"{indent}{toggle_icon}  {icon}  {item}"
                item_tags = [full_path]
                
                # 标记新增项
                norm_full = os.path.normpath(full_path)
                if is_dir:
                    # 检查该文件夹或其任何子文件夹是否包含新增文件（支持多级）
                    has_new = any(p.startswith(norm_full + os.sep) for p in self.newly_added_paths)
                    if has_new:
                        # 包含新增内容的文件夹：蓝色粗体（由 tag_configure 决定）
                        display_text = f"{indent}{toggle_icon}  🔵 NEW {icon} {item}"
                        item_tags.append("new_folder")
                elif norm_full in self.newly_added_paths:
                    # 新增的图片文件：红色粗体（由 tag_configure 决定）
                    display_text = f"{indent}{toggle_icon}  🔴 NEW {icon} {item}"
                    item_tags.append("new_category")

                self.tree.insert("", idx + 1 + i, values=(check_val, display_text), tags=tuple(item_tags))
        except Exception as e:
            self.log(f"展开失败: {e}")

    def _collapse_manual_node(self, parent_id, parent_path):
        """手动折叠节点：删除所有子孙项"""
        all_ids = self.tree.get_children("")
        idx = all_ids.index(parent_id)
        
        items_to_delete = []
        parent_prefix = parent_path + os.sep
        
        for i in range(idx + 1, len(all_ids)):
            child_id = all_ids[i]
            child_path = self.tree.item(child_id, "tags")[0]
            if child_path.startswith(parent_prefix):
                items_to_delete.append(child_id)
                # 同时清除状态
                if child_path in self.node_states:
                    del self.node_states[child_path]
            else:
                # 已经超出子孙范围
                break
        
        if items_to_delete:
            self.tree.delete(*items_to_delete)

    def _update_manual_children_check(self, parent_id, parent_path, val):
        """手动更新子项勾选状态"""
        all_ids = self.tree.get_children("")
        try:
            idx = all_ids.index(parent_id)
        except ValueError: return
        
        parent_prefix = parent_path + os.sep
        for i in range(idx + 1, len(all_ids)):
            child_id = all_ids[i]
            child_path = self.tree.item(child_id, "tags")[0]
            if child_path.startswith(parent_prefix):
                current_vals = list(self.tree.item(child_id, "values"))
                current_vals[0] = val
                self.tree.item(child_id, values=tuple(current_vals))
                
                if val == "☑":
                    self.selected_paths.add(child_path)
                else:
                    self.selected_paths.discard(child_path)
            else:
                break

    def _update_children_check_ui_only(self, parent_id, val):
        """仅更新界面上的勾选状态，不操作 selected_paths 集合（适配手动树）"""
        all_ids = self.tree.get_children("")
        try:
            idx = all_ids.index(parent_id)
            parent_path = self.tree.item(parent_id, "tags")[0]
        except (ValueError, IndexError): return
        
        parent_prefix = parent_path + os.sep
        for i in range(idx + 1, len(all_ids)):
            child_id = all_ids[i]
            child_path = self.tree.item(child_id, "tags")[0]
            if child_path.startswith(parent_prefix):
                current_vals = list(self.tree.item(child_id, "values"))
                current_vals[0] = val
                self.tree.item(child_id, values=tuple(current_vals))
            else:
                break

    def on_tree_double_click(self, event):
        """双击逻辑：文件夹切换展开，图片打开原图"""
        item_id = self.tree.identify_row(event.y)
        if not item_id: return
        
        full_path = self.tree.item(item_id, "tags")[0]
        
        if os.path.isdir(full_path):
            self._toggle_node(item_id, full_path)
        elif os.path.exists(full_path) and os.path.isfile(full_path):
            # 检查是否为图片文件
            ext = os.path.splitext(full_path)[1].lower()
            if ext in ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'):
                try:
                    os.startfile(full_path)
                    self._update_status(f"🖼 已打开图片: {os.path.basename(full_path)}")
                except Exception as e:
                    self._update_status(f"❌ 打开失败: {e}", is_error=True)

    def show_context_menu(self, event):
        """显示右键菜单：根据类型区分"""
        item_id = self.tree.identify_row(event.y)
        if item_id:
            full_path = self.tree.item(item_id, "tags")[0]
            if not os.path.exists(full_path): return
            
            # 移除右键自动选中，避免背景色盖住红色/绿色标记
            # self.tree.selection_set(item_id)
            self.tree.focus(item_id)
            
            # 检查是否为图片文件
            ext = os.path.splitext(full_path)[1].lower()
            if os.path.isfile(full_path) and ext in ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'):
                self.img_menu.post(event.x_root, event.y_root)
            else:
                self.file_menu.post(event.x_root, event.y_root)

    def menu_open_folder(self):
        """右键菜单：打开所在目录"""
        item_id = self.tree.focus()
        if not item_id: return
        full_path = self.tree.item(item_id, "tags")[0]
        if os.path.exists(full_path):
            try:
                if os.path.isdir(full_path):
                    os.startfile(full_path)
                else:
                    os.startfile(os.path.dirname(full_path))
            except Exception as e:
                self._update_status(f"❌ 无法打开目录: {e}", is_error=True)

    def menu_view(self):
        """右键菜单：打开图片"""
        item_id = self.tree.focus()
        if not item_id: return
        full_path = self.tree.item(item_id, "tags")[0]
        if os.path.exists(full_path):
            try:
                os.startfile(full_path)
            except Exception as e:
                self._update_status(f"❌ 无法打开图片: {e}", is_error=True)

    def menu_delete(self):
        """右键菜单：删除"""
        item_id = self.tree.focus()
        if not item_id: return
        full_path = self.tree.item(item_id, "tags")[0]
        
        filename = os.path.basename(full_path)
        if messagebox.askyesno("确认删除", f"确定要永久删除 '{filename}' 吗？\n此操作不可撤销。"):
            try:
                if os.path.isdir(full_path):
                    import shutil
                    shutil.rmtree(full_path)
                else:
                    os.remove(full_path)
                
                self.tree.delete(item_id)
                self.selected_paths.discard(full_path)
                self._update_status(f"🗑 已删除: {filename}")
            except Exception as e:
                self._update_status(f"❌ 删除失败: {e}", is_error=True)

    def select_folder(self):
        initial_dir = self.source_path.get() if self.source_path.get() and os.path.isdir(self.source_path.get()) else None
        p = filedialog.askdirectory(
            title="选择包含图片的文件夹",
            initialdir=initial_dir
        )
        if p:
            self.source_path.set(p)
            self.output_dir = p
            self.is_excel_mode = False
            self.selected_sheet.set("")
            self.sheet_combo['values'] = []
            self.log(f"已加载目录: {os.path.basename(p)}")
            self._update_status(f"📍 已选目录: {p}")
            self.refresh_btn.config(state="normal")
            self.selected_paths.clear()
            self.refresh_tree(reset_page=True, clear_markers=True)

    def _select_all_images_recursive(self, folder_path):
        """递归选中目录下所有图片文件"""
        try:
            for item in os.listdir(folder_path):
                full_path = os.path.join(folder_path, item)
                if os.path.isdir(full_path):
                    self._select_all_images_recursive(full_path)
                elif os.path.isfile(full_path):
                    ext = os.path.splitext(full_path)[1].lower()
                    if ext in ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'):
                        self.selected_paths.add(full_path)
        except Exception as e:
            pass

    def _deselect_all_images_recursive(self, folder_path):
        """递归取消目录下所有图片文件的选中"""
        try:
            for item in os.listdir(folder_path):
                full_path = os.path.join(folder_path, item)
                if os.path.isdir(full_path):
                    self._deselect_all_images_recursive(full_path)
                elif os.path.isfile(full_path):
                    ext = os.path.splitext(full_path)[1].lower()
                    if ext in ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'):
                        self.selected_paths.discard(full_path)
        except Exception as e:
            pass

    def _count_images_in_folder(self, folder_path):
        """统计文件夹下图片总数和已选中数量"""
        total = 0
        selected = 0
        try:
            for item in os.listdir(folder_path):
                full_path = os.path.join(folder_path, item)
                if os.path.isdir(full_path):
                    sub_total, sub_selected = self._count_images_in_folder(full_path)
                    total += sub_total
                    selected += sub_selected
                elif os.path.isfile(full_path):
                    ext = os.path.splitext(full_path)[1].lower()
                    if ext in ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'):
                        total += 1
                        if full_path in self.selected_paths:
                            selected += 1
        except Exception as e:
            pass
        return total, selected

    def select_reference_image(self):
        p = filedialog.askopenfilename(
            title="选择参考图",
            filetypes=[("图片文件", "*.png *.jpg *.jpeg *.gif *.bmp *.webp"), ("所有文件", "*.*")]
        )
        if p:
            self.reference_image_path = p
            try:
                img = Image.open(p)
                img.thumbnail((300, 300))
                photo = ImageTk.PhotoImage(img)
                self.ref_preview_label.config(image=photo, text="")
                self.ref_preview_label.image = photo
                self._update_status(f"📍 已选参考图: {os.path.basename(p)}")
                self.log(f"已选择参考图: {os.path.basename(p)}")
            except Exception as e:
                self._update_status(f"❌ 加载参考图失败: {e}", is_error=True)

    def _open_image(self, img_path):
        try:
            import subprocess
            subprocess.Popen(['start', '', img_path], shell=True)
        except Exception as e:
            self.log(f"打开图片失败: {e}")

    def select_reference_image_for_settings(self):
        files = filedialog.askopenfilenames(
            title="选择参考图（可多选）",
            filetypes=[("图片文件", "*.png *.jpg *.jpeg *.gif *.bmp *.webp"), ("所有文件", "*.*")]
        )
        if files:
            if not hasattr(self, 'reference_image_paths'):
                self.reference_image_paths = []
            self.reference_image_paths.extend(list(files))
            self._update_status(f"📍 已选 {len(self.reference_image_paths)} 张参考图")
            self.log(f"已选择 {len(files)} 张参考图，当前共 {len(self.reference_image_paths)} 张")

    def select_file(self):
        initial_dir = os.path.dirname(self.source_path.get()) if self.source_path.get() and os.path.isfile(self.source_path.get()) else None
        p = filedialog.askopenfilename(
            title="选择要提取图片的 Excel 文件",
            initialdir=initial_dir,
            filetypes=[("Excel文件", "*.xlsx *.xlsm"), ("所有文件", "*.*")]
        )
        if p:
            self.source_path.set(p)
            self.output_dir = os.path.dirname(p)
            self.is_excel_mode = True
            try:
                wb = load_workbook(p, read_only=True, keep_links=False)
                self.sheet_combo['values'] = wb.sheetnames
                if wb.sheetnames:
                    self.sheet_combo.current(0)
                wb.close()
                self.log(f"加载文件: {os.path.basename(p)}")
                self._update_status(f"📍 已选表格: {p}")
                self.refresh_btn.config(state="normal")
                self.selected_paths.clear()
                self.refresh_tree(reset_page=True, clear_markers=True)
            except Exception as e:
                self._update_status(f"❌ 加载失败: {e}", is_error=True)

    def select_role(self, role_type):
        self.ai_role_type.set(role_type)
        
        self.ai_role.set(self.role_prompts.get(role_type, ""))
        
        role_buttons = {
            "通用图片": self.role_btn_general,
            "自定义": self.role_btn_custom,
            "参考图生图": self.role_btn_reference
        }

        for role, btn in role_buttons.items():
            if role == role_type:
                btn.config(bg="#333333", fg="white")
            else:
                btn.config(bg="#ffffff", fg="#333333")
        
        self._update_status(f"已选择角色: {role_type}")


    def on_model_change(self, event=None):
        selected_model = self.ai_model.get()
        
        if selected_model in ["gpt-image-1.5-all", "gpt-image-2-all", "gpt-image-2"]:
            self.aspect_frame.pack_forget()
            self.size_frame.pack_forget()
            self.think_frame.pack_forget()
            self.gpt_size_frame.pack(side="left", padx=(0, 5))
            self.gpt_quality_frame.pack(side="left", padx=(0, 5))
            self.nano_aspect_ratio.set("auto")
        else:
            self.gpt_size_frame.pack_forget()
            self.gpt_quality_frame.pack_forget()
            self.aspect_frame.pack(side="left", padx=(0, 5))
            self.size_frame.pack(side="left", padx=(0, 5))
            
            if selected_model == "gemini-3-pro-image-preview":
                self.think_frame.pack_forget()
                self.nano_thinking_level.set("")
            else:
                self.think_frame.pack(side="left")

    def show_model_context_menu(self, event):
        menu = tk.Menu(self.root, tearoff=0)
        current_model = self.ai_model.get()
        
        if current_model == "---":
            return
        
        is_pinned = current_model in self.pinned_models
        
        if is_pinned:
            menu.add_command(label="取消置顶", command=lambda: self.toggle_pin_model(current_model))
        else:
            menu.add_command(label="置顶模型", command=lambda: self.toggle_pin_model(current_model))
        
        menu.post(event.x_root, event.y_root)

    def switch_function(self, func_type):
        if func_type == "image":
            self.func_btn_image.config(bg="#333333", fg="white")
            self.func_btn_excel.config(bg="#ffffff", fg="#333333")
            self.image_opt_panel.pack(fill="both", expand=True)
            self.excel_extract_panel.pack_forget()
            self.excel_run_btn.pack_forget()
            self._update_status("✅ 已切换到图片优化模式")
        else:
            self.func_btn_excel.config(bg="#333333", fg="white")
            self.func_btn_image.config(bg="#ffffff", fg="#333333")
            self.image_opt_panel.pack_forget()
            self.excel_extract_panel.pack(fill="both", expand=True)
            self.excel_run_btn.pack(side="left", padx=5)
            self._update_status("✅ 已切换到表格提取图片模式")

    def start_excel_task(self):
        path = self.source_path.get()
        sheet = self.selected_sheet.get()
        col = self.id_column.get()
        mode = self.save_mode.get()

        if not path:
            messagebox.showwarning("提示", "请先选择表格文件")
            return
            
        if not sheet:
            messagebox.showwarning("提示", "请选择工作表")
            return
            
        self.excel_run_btn.config(state="disabled", text="正在处理...")
        self.refresh_btn.config(state="disabled")
        self.newly_added_paths.clear()
        self._update_status("正在初始化...")
        self.log("表格提取任务已启动...")
        
        threading.Thread(target=self.process, args=(path, sheet, col, mode), daemon=True).start()

    def confirm_resubmit(self):
        pending_count = 0
        failed_count = 0
        
        if hasattr(self, '_pending_task_queue') and self._pending_task_queue:
            pending_count = len(self._pending_task_queue)
        
        if hasattr(self, '_failed_task_list') and self._failed_task_list:
            failed_count = len(self._failed_task_list)
        
        if pending_count == 0 and failed_count == 0:
            self.log("⚠️ 没有正在处理或失败的任务")
            return
        
        msg = f"当前任务状态：\n\n"
        msg += f"🔄 进行中：{pending_count} 个\n"
        msg += f"❌ 已失败：{failed_count} 个\n"
        msg += f"\n共 {pending_count + failed_count} 个任务将重新提交。\n\n确定要继续吗？"
        
        result = messagebox.askyesno("确认重新提交", msg)
        if result:
            self.log("🔄 用户触发重新提交...")
            self._resubmit_pending_tasks()

    def _resubmit_pending_tasks(self):
        """重新提交所有处理中和失败的任务"""
        pending_tasks = list(self._pending_task_queue) if hasattr(self, '_pending_task_queue') else []
        failed_tasks = list(self._failed_task_list) if hasattr(self, '_failed_task_list') else []
        
        all_tasks = pending_tasks + failed_tasks
        if not all_tasks:
            self.log("⚠️ 没有正在处理或失败的任务")
            return
        
        api_key = self.yumai_api_key.get().strip()
        if not api_key:
            messagebox.showwarning("提示", "请先在 API 设置中配置密钥。")
            return
        
        self.log(f"📋 共 {len(all_tasks)} 个任务需要重新提交（进行中: {len(pending_tasks)}, 已失败: {len(failed_tasks)}）...")
        
        def do_resubmit():
            total = len(all_tasks)
            completed_count = 0
            failed_count = 0
            lock = threading.Lock()
            
            # 同步全局总任务数
            with lock:
                self.total_tasks = max(self.total_tasks, total)
            
            nano_client = NanoAPIClient(api_key=api_key)
            current_model = self.ai_model.get()
            role_desc = self.ai_role.get()
            aspect_ratio = self.nano_aspect_ratio.get() or "1:1"
            image_size = self.nano_image_size.get() or "2K"
            thinking_level = self.nano_thinking_level.get() or None
            quality = self.gpt_quality.get() or "auto"
            
            def resubmit_single_task(task_info):
                nonlocal completed_count, failed_count, total
                index = task_info["index"]
                img_path = task_info["img_path"]
                current_prompt = task_info.get("prompt", role_desc)
                images_list = task_info.get("images_list", [])
                
                try:
                    self.log(f"[{index}/{total}] 重新提交任务: {os.path.basename(img_path)}")
                    
                    resp_data = nano_client.generate_media(
                        prompt=current_prompt,
                        images=images_list,
                        aspect_ratio=aspect_ratio,
                        image_size=image_size,
                        thinking_level=thinking_level,
                        quality=quality,
                        count=1,
                        model=current_model
                    )
                    
                    data = resp_data.get("data", {}) if resp_data else {}
                    result_url = None
                    new_task_id = None
                    
                    if isinstance(data, list) and len(data) > 0:
                        first_item = data[0]
                        if isinstance(first_item, dict):
                            result_url = first_item.get("url") or first_item.get("b64_json")
                    
                    if not result_url and isinstance(data, dict):
                        task_ids = data.get("task_ids") or data.get("任务ids") or data.get("taskIds") or []
                        if task_ids:
                            new_task_id = task_ids[0] if isinstance(task_ids, list) else task_ids
                        else:
                            new_task_id = data.get("task_id") or data.get("taskId") or data.get("任务id")
                    
                    if not new_task_id and not result_url:
                        new_task_id = resp_data.get("task_id") or resp_data.get("taskId") or resp_data.get("任务id")
                    
                    if result_url:
                        safe_log(f"[{index}/{total}] 重新提交后直接返回结果")
                        self._download_and_save_ai_image(img_path, result_url)
                        with lock:
                            completed_count += 1
                            pending_count = len(self._pending_task_queue) if hasattr(self, '_pending_task_queue') else 0
                            failed_list_count = len(self._failed_task_list) if hasattr(self, '_failed_task_list') else 0
                            self._update_progress(completed_count, failed_count + failed_list_count, total, pending_count)
                        return
                    
                    if new_task_id:
                        self.log(f"[{index}/{total}] 重新提交成功，新任务ID: {new_task_id}")
                        
                        timeout_minutes = self.ai_timeout_minutes.get()
                        max_timeout_seconds = timeout_minutes * 60
                        max_resubmit_retries = self.ai_retry_count.get()
                        resubmit_retry = 0
                        
                        while resubmit_retry <= max_resubmit_retries:
                            try:
                                max_poll_retries = int(max_timeout_seconds / 3)
                                poll_retries = 0
                                poll_result_url = ""
                                poll_start_time = time.time()
                                
                                while poll_retries < max_poll_retries:
                                    elapsed = time.time() - poll_start_time
                                    if elapsed > max_timeout_seconds:
                                        raise Exception(f"任务超时({timeout_minutes}分钟)")
                                    
                                    try:
                                        status_data = nano_client.get_task_status(new_task_id)
                                        state = status_data.get("state", "")
                                        is_final = status_data.get("is_final", False)
                                        
                                        if is_final:
                                            if state == "success":
                                                poll_result_url = status_data.get("result_url", "")
                                                break
                                            elif state == "failed":
                                                error_msg = status_data.get("error", "未知错误")
                                                raise Exception(f"任务失败: {error_msg}")
                                    except Exception as e:
                                        if "任务失败" in str(e) or "任务提交失败" in str(e) or "任务超时" in str(e):
                                            raise
                                    
                                    threading.Event().wait(3)
                                    poll_retries += 1
                                
                                if poll_result_url:
                                    safe_log(f"[{index}/{total}] 生图完成，正在下载图片...")
                                    self._download_and_save_ai_image(img_path, poll_result_url)
                                    
                                    # 从待处理队列中移除已完成的任务
                                    if hasattr(self, '_pending_task_queue'):
                                        self._pending_task_queue = [t for t in self._pending_task_queue if t["index"] != index]
                                    # 从失败列表中移除（如果存在）
                                    if hasattr(self, '_failed_task_list'):
                                        self._failed_task_list = [t for t in self._failed_task_list if t["index"] != index]
                                    
                                    with lock:
                                        completed_count += 1
                                        pending_count = len(self._pending_task_queue) if hasattr(self, '_pending_task_queue') else 0
                                        failed_list_count = len(self._failed_task_list) if hasattr(self, '_failed_task_list') else 0
                                        self._update_progress(completed_count, failed_count + failed_list_count, total, pending_count)
                                    return
                                else:
                                    raise Exception("任务超时或未返回结果")
                                
                            except Exception as e:
                                error_str = str(e)
                                if resubmit_retry < max_resubmit_retries:
                                    resubmit_retry += 1
                                    with lock:
                                        total += 1
                                        self.total_tasks = total
                                    self.log(f"[{index}/{total}] {error_str}，再次重新提交... ({resubmit_retry}/{max_resubmit_retries})")
                                    
                                    try:
                                        retry_resp = nano_client.generate_media(
                                            prompt=current_prompt,
                                            images=images_list,
                                            aspect_ratio=aspect_ratio,
                                            image_size=image_size,
                                            thinking_level=thinking_level,
                                            quality=quality,
                                            count=1,
                                            model=current_model
                                        )
                                        retry_data = retry_resp.get("data", {}) if retry_resp else {}
                                        if isinstance(retry_data, dict):
                                            retry_task_ids = retry_data.get("task_ids") or retry_data.get("任务ids") or []
                                            if retry_task_ids:
                                                new_task_id = retry_task_ids[0] if isinstance(retry_task_ids, list) else retry_task_ids
                                            else:
                                                new_task_id = retry_data.get("task_id") or retry_data.get("taskId")
                                        if not new_task_id:
                                            new_task_id = retry_resp.get("task_id") or retry_resp.get("taskId")
                                        if new_task_id:
                                            self.log(f"[{index}/{total}] 再次重新提交成功，新任务ID: {new_task_id}")
                                            continue
                                        else:
                                            raise Exception("未返回task_id")
                                    except Exception as retry_err:
                                        raise Exception(f"重新提交失败: {retry_err}")
                                else:
                                    with lock:
                                        failed_count += 1
                                        pending_count = len(self._pending_task_queue) if hasattr(self, '_pending_task_queue') else 0
                                        failed_list_count = len(self._failed_task_list) if hasattr(self, '_failed_task_list') else 0
                                        self._update_progress(completed_count, failed_count + failed_list_count, total, pending_count)
                                    safe_log(f"任务失败: {os.path.basename(img_path)} - {error_str}")
                                    return
                    else:
                        raise Exception("重新提交未返回task_id或结果")
                        
                except Exception as e:
                    with lock:
                        failed_count += 1
                        pending_count = len(self._pending_task_queue) if hasattr(self, '_pending_task_queue') else 0
                        failed_list_count = len(self._failed_task_list) if hasattr(self, '_failed_task_list') else 0
                        self._update_progress(completed_count, failed_count + failed_list_count, total, pending_count)
                    safe_log(f"重新提交失败: {os.path.basename(img_path)} - {e}")
            
            threads = []
            for task_info in all_tasks:
                t = threading.Thread(target=resubmit_single_task, args=(task_info,), daemon=True)
                threads.append(t)
                t.start()
            
            for t in threads:
                t.join()
            
            self.log(f"🎉 重新提交完成 - 成功: {completed_count}, 失败: {failed_count}")
            self.msg_queue.put({"type": "done"})
        
        threading.Thread(target=do_resubmit, daemon=True).start()

    def _update_progress(self, completed, failed, total, pending=None):
        self.total_tasks = total  # 同步到全局供UI显示
        percent = ((completed + failed) / total) * 100 if total > 0 else 0
        pending_count = pending if pending is not None else (total - completed - failed)
        remaining = pending_count + failed
        status_msg = f"AI 优化中: ✅{completed} | 🔄{pending_count} | ❌{failed} | 剩余:{remaining}/{total}"
        self.msg_queue.put({"type": "progress", "percent": percent, "status": status_msg, "completed": completed, "total": total, "failed": failed, "pending": pending_count})

    def start_ai_task(self):
        self.newly_added_paths.clear()
        self._pending_task_queue = []
        self._failed_task_list = []

        selected = list(self.selected_paths)
        image_paths = [p for p in selected if os.path.isfile(p) and os.path.splitext(p)[1].lower() in ('.png', '.jpg', '.jpeg', '.bmp', '.gif', '.webp')]
        
        if not image_paths:
            messagebox.showwarning("提示", "请先在右侧预览树中勾选需要优化的图片文件。")
            return

        yumai_key = self.yumai_api_key.get().strip()
        if not yumai_key:
            messagebox.showwarning("提示", "请先在 API 设置中输入 API Key。")
            return

        role_type = self.ai_role_type.get()
        if role_type == "参考图生图" and not self.reference_image_paths:
            messagebox.showwarning("提示", "请先在AI角色设置中上传参考图。")
            return

        self.last_processed_path = ""
        self.newly_added_paths.clear()
        
        self.selected_paths.clear()
        for item_id in self.tree.get_children():
            vals = list(self.tree.item(item_id, "values"))
            if vals:
                vals[0] = "☐"
                self.tree.item(item_id, values=tuple(vals))
            self._update_children_check_ui_only(item_id, "☐")

        self._update_status(f"🚀 准备优化 {len(image_paths)} 张图片...")
        self._update_task_progress(total=len(image_paths))
        
        threading.Thread(target=self.ai_process, args=(image_paths, yumai_key), daemon=True).start()

    def _prepare_image(self, img_path):
        img = Image.open(img_path)
        if img.mode in ("RGBA", "P", "CMYK", "LA"):
            img = img.convert("RGB")
        elif img.mode == "L":
            img = img.convert("RGB")
            
        w, h = img.size
        
        needs_resize = False
        if w < 256 or h < 256:
            scale = max(256 / w, 256 / h)
            new_size = (int(w * scale) + 1, int(h * scale) + 1)
            needs_resize = True
        elif w > 2048 or h > 2048:
            scale = min(2048 / w, 2048 / h)
            new_size = (int(w * scale), int(h * scale))
            needs_resize = True

        if needs_resize:
            img = img.resize(new_size, Image.BILINEAR)

        buffered = BytesIO()
        img.save(buffered, format="JPEG", quality=85, optimize=True)
        encoded = base64.b64encode(buffered.getvalue()).decode("utf-8")
        return encoded, f"data:image/jpeg;base64,{encoded}", w, h

    def ai_process(self, image_paths, api_key):
        total = len(image_paths)
        role_desc = self.ai_role.get()
        role_type = self.ai_role_type.get()
        
        if not role_desc or not role_desc.strip():
            self.msg_queue.put({"type": "error", "content": "请先在 AI 角色设置中输入提示词"})
            self.msg_queue.put({"type": "ai_reset"})
            return
        
        is_llm_mode = (role_type == "LLM 大模型")
        is_reference_mode = (role_type == "参考图生图")
        
        aspect_ratio = self.nano_aspect_ratio.get() or "1:1"
        image_size = self.nano_image_size.get() or "2K"
        thinking_level = self.nano_thinking_level.get() or None
        quality = self.gpt_quality.get() or "auto"
        max_retries = self.retry_count.get()
        
        completed_count = 0
        failed_count = 0
        total_tasks = total  # 动态总任务数，包含重试和新提交
        lock = threading.Lock()
        log_lock = threading.Lock()
        
        task_queue = []
        task_queue_lock = threading.Lock()

        def safe_log(msg):
            """线程安全的日志输出，保证顺序"""
            with log_lock:
                self.log(msg)

        def upload_and_submit(img_path, index):
            nonlocal completed_count, failed_count, total_tasks
            
            safe_log(f"[{index}/{total_tasks}] 开始提交任务: {os.path.basename(img_path)}")
            
            try:
                current_prompt = role_desc
                if is_llm_mode:
                    safe_log(f"[{index}/{total}] LLM 正在分析图片...")
                    try:
                        llm_prompt = self._call_llm_for_prompt(img_path, api_key)
                        if llm_prompt:
                            current_prompt = llm_prompt
                            safe_log(f"[{index}/{total}] LLM 生成提示词成功")
                        else:
                            safe_log(f"[{index}/{total}] LLM 未返回有效提示词，使用默认提示词")
                    except Exception as e:
                        safe_log(f"[{index}/{total}] LLM 调用失败，使用默认提示词: {e}")
                
                max_upload_retries = 3
                
                if is_reference_mode:
                    images_list = []
                    safe_log(f"[{index}/{total}] 上传 {len(self.reference_image_paths)} 张参考图到OSS...")
                    for i, ref_path in enumerate(self.reference_image_paths, 1):
                        ref_oss_url = None
                        ref_oss_msg = ""
                        ref_upload_retry = 0
                        while ref_upload_retry < max_upload_retries:
                            ref_oss_url, ref_oss_msg = self.oss_manager.upload_image(ref_path)
                            if ref_oss_url:
                                break
                            ref_upload_retry += 1
                            if ref_upload_retry < max_upload_retries:
                                threading.Event().wait(2)
                        
                        if not ref_oss_url:
                            raise Exception(f"参考图 {i} 上传失败: {ref_oss_msg}")
                        
                        images_list.append(ref_oss_url)
                        safe_log(f"[{index}/{total}] 参考图 {i} 上传成功: {os.path.basename(ref_path)}")
                    
                    safe_log(f"[{index}/{total}] 上传选中图片到OSS...")
                    img_oss_url = None
                    img_oss_msg = ""
                    img_upload_retry = 0
                    while img_upload_retry < max_upload_retries:
                        img_oss_url, img_oss_msg = self.oss_manager.upload_image(img_path)
                        if img_oss_url:
                            break
                        img_upload_retry += 1
                        if img_upload_retry < max_upload_retries:
                            threading.Event().wait(2)
                    
                    if not img_oss_url:
                        raise Exception(f"选中图片上传失败: {img_oss_msg}")
                    
                    images_list.append(img_oss_url)
                    safe_log(f"[{index}/{total}] 共 {len(images_list)} 张图片上传成功，提交生图任务...")
                else:
                    safe_log(f"[{index}/{total}] 上传图片到OSS...")
                    
                    upload_retry = 0
                    oss_url = None
                    oss_msg = ""
                    
                    while upload_retry < max_upload_retries:
                        oss_url, oss_msg = self.oss_manager.upload_image(img_path)
                        if oss_url:
                            break
                        upload_retry += 1
                        if upload_retry < max_upload_retries:
                            threading.Event().wait(2)
                    
                    if not oss_url:
                        raise Exception(f"OSS 上传失败: {oss_msg}")
                    
                    images_list = [oss_url]
                    safe_log(f"[{index}/{total}] 图片上传成功，提交生图任务...")
                
                nano_client = NanoAPIClient(api_key=api_key)
                
                current_model = self.ai_model.get()
                max_submit_retries = self.ai_retry_count.get()
                submit_retry = 0
                resp_data = None
                
                models_to_try = [current_model]
                if self.auto_switch_model.get() and self.fallback_models:
                    models_to_try.extend([m for m in self.fallback_models if m != current_model])
                
                model_index = 0
                while submit_retry < max_submit_retries:
                    try:
                        model_to_use = models_to_try[model_index % len(models_to_try)]
                        if model_to_use != current_model:
                            safe_log(f"[{index}/{total}] 切换到备用模型: {model_to_use}")
                        
                        safe_log(f"[{index}/{total}] 正在提交生图任务（模型: {model_to_use}）...")
                        resp_data = nano_client.generate_media(
                            prompt=current_prompt,
                            images=images_list,
                            aspect_ratio=aspect_ratio,
                            image_size=image_size,
                            thinking_level=thinking_level,
                            quality=quality,
                            count=1,
                            model=model_to_use
                        )
                        safe_log(f"[{index}/{total}] 生图任务提交成功")
                        safe_log(f"[{index}/{total}] API响应: {resp_data}")
                        break
                    except Exception as e:
                        submit_retry += 1
                        if submit_retry < max_submit_retries:
                            if self.auto_switch_model.get() and self.fallback_models:
                                model_index += 1
                                if model_index < len(models_to_try):
                                    safe_log(f"[{index}/{total}] 任务提交失败，尝试切换模型... ({submit_retry}/{max_submit_retries})")
                                else:
                                    safe_log(f"[{index}/{total}] 所有备用模型已尝试，继续重试... ({submit_retry}/{max_submit_retries})")
                            else:
                                safe_log(f"[{index}/{total}] 任务提交失败，重试中... ({submit_retry}/{max_submit_retries})")
                            threading.Event().wait(2)
                        else:
                            raise Exception(f"任务提交失败: {e}")
                
                data = resp_data.get("data", {}) if resp_data else {}
                
                task_id = None
                result_url = None
                
                if isinstance(data, list) and len(data) > 0:
                    first_item = data[0]
                    if isinstance(first_item, dict):
                        result_url = first_item.get("url") or first_item.get("b64_json")
                        if result_url:
                            safe_log(f"[{index}/{total}] 生图任务直接返回结果")
                
                if not task_id and not result_url and isinstance(data, dict):
                    task_ids = (
                        data.get("task_ids") or 
                        data.get("任务ids") or 
                        data.get("taskIds") or 
                        []
                    )
                    if task_ids:
                        task_id = task_ids[0] if isinstance(task_ids, list) else task_ids
                    else:
                        task_id = data.get("task_id") or data.get("taskId") or data.get("任务id")
                
                if not task_id and not result_url:
                    task_id = resp_data.get("task_id") or resp_data.get("taskId") or resp_data.get("任务id")
                
                if not task_id and not result_url:
                    safe_log(f"[{index}/{total}] 完整响应: {resp_data}")
                    raise Exception(f"任务提交失败: 未获取到task_id或结果")
                
                if result_url:
                    safe_log(f"[{index}/{total_tasks}] 生图完成，正在下载图片...")
                    self._download_and_save_ai_image(img_path, result_url)
                    
                    # 从待处理队列中移除已完成的任务
                    if hasattr(self, '_pending_task_queue'):
                        self._pending_task_queue = [t for t in self._pending_task_queue if t["index"] != index]
                    
                    with lock:
                        completed_count += 1
                        pending_count = len(self._pending_task_queue) if hasattr(self, '_pending_task_queue') else 0
                        self._update_progress(completed_count, failed_count, total_tasks, pending_count)
                else:
                    safe_log(f"[{index}/{total_tasks}] 任务ID: {task_id}，已加入队列")
                    
                    with task_queue_lock:
                        task_queue.append({
                            "index": index,
                            "img_path": img_path,
                            "task_id": task_id,
                            "nano_client": nano_client,
                            "status": "pending",
                            "prompt": current_prompt,
                            "images_list": images_list,
                            "aspect_ratio": aspect_ratio,
                            "image_size": image_size,
                            "thinking_level": thinking_level,
                            "quality": quality,
                            "model": model_to_use
                        })
                
            except Exception as e:
                with lock:
                    failed_count += 1
                    pending_count = len(self._pending_task_queue) if hasattr(self, '_pending_task_queue') else 0
                    self._update_progress(completed_count, failed_count, total, pending_count)
                safe_log(f"提交失败: {os.path.basename(img_path)} - {e}")
                self.msg_queue.put({"type": "ai_failed", "path": img_path, "error": str(e)})
                # 记录失败任务供重新提交
                if hasattr(self, '_failed_task_list'):
                    self._failed_task_list.append({
                        "index": index,
                        "img_path": img_path,
                        "prompt": current_prompt if 'current_prompt' in locals() else "",
                        "images_list": images_list if 'images_list' in locals() else [],
                        "aspect_ratio": aspect_ratio if 'aspect_ratio' in locals() else "1:1",
                        "image_size": image_size if 'image_size' in locals() else "2K",
                        "thinking_level": thinking_level if 'thinking_level' in locals() else None,
                        "quality": quality if 'quality' in locals() else "auto",
                        "model": model_to_use if 'model_to_use' in locals() else self.ai_model.get()
                    })

        def poll_and_download(task_info):
            nonlocal completed_count, failed_count, total_tasks
            
            index = task_info["index"]
            img_path = task_info["img_path"]
            task_id = task_info["task_id"]
            nano_client = task_info["nano_client"]
            
            # 用于超时重试的信息
            current_prompt = task_info.get("prompt", "")
            images_list = task_info.get("images_list", [])
            aspect_ratio = task_info.get("aspect_ratio", "1:1")
            image_size = task_info.get("image_size", "2K")
            thinking_level = task_info.get("thinking_level")
            quality = task_info.get("quality", "auto")
            current_model = task_info.get("model", self.ai_model.get())
            
            timeout_minutes = self.ai_timeout_minutes.get()
            max_timeout_seconds = timeout_minutes * 60
            max_resubmit_retries = self.ai_retry_count.get()
            resubmit_retry = 0
            
            safe_log(f"[{index}/{total_tasks}] 开始轮询任务: {task_id} (超时: {timeout_minutes}分钟)")
            
            while resubmit_retry <= max_resubmit_retries:
                try:
                    max_poll_retries = int(max_timeout_seconds / 3)
                    poll_retries = 0
                    result_url = ""
                    start_time = time.time()
                    
                    while poll_retries < max_poll_retries:
                        elapsed = time.time() - start_time
                        if elapsed > max_timeout_seconds:
                            raise Exception(f"任务超时({timeout_minutes}分钟)")
                        
                        try:
                            status_data = nano_client.get_task_status(task_id)
                            state = status_data.get("state", "")
                            is_final = status_data.get("is_final", False)
                            
                            if is_final:
                                if state == "success":
                                    result_url = status_data.get("result_url", "")
                                    break
                                elif state == "failed":
                                    error_msg = status_data.get("error", "未知错误")
                                    raise Exception(f"任务失败: {error_msg}")
                        except Exception as e:
                            if "任务失败" in str(e) or "任务提交失败" in str(e) or "任务超时" in str(e):
                                raise
                            
                        threading.Event().wait(3)
                        poll_retries += 1
                    
                    if result_url:
                        safe_log(f"[{index}/{total_tasks}] 生图完成，正在下载图片...")
                        self._download_and_save_ai_image(img_path, result_url)
                        
                        # 从待处理队列中移除已完成的任务
                        if hasattr(self, '_pending_task_queue'):
                            self._pending_task_queue = [t for t in self._pending_task_queue if t["index"] != index]
                        # 从失败列表中移除（如果存在）
                        if hasattr(self, '_failed_task_list'):
                            self._failed_task_list = [t for t in self._failed_task_list if t["index"] != index]
                        
                        with lock:
                            completed_count += 1
                            pending_count = len(self._pending_task_queue) if hasattr(self, '_pending_task_queue') else 0
                            self._update_progress(completed_count, failed_count, total_tasks, pending_count)
                        return
                    else:
                        raise Exception("任务超时或未返回结果")
                    
                except Exception as e:
                    error_str = str(e)
                    if resubmit_retry < max_resubmit_retries:
                        resubmit_retry += 1
                        with lock:
                            total_tasks += 1
                        safe_log(f"[{index}/{total_tasks}] {error_str}，正在重新提交任务... ({resubmit_retry}/{max_resubmit_retries})")
                        
                        try:
                            resp_data = nano_client.generate_media(
                                prompt=current_prompt,
                                images=images_list,
                                aspect_ratio=aspect_ratio,
                                image_size=image_size,
                                thinking_level=thinking_level,
                                quality=quality,
                                count=1,
                                model=current_model
                            )
                            
                            data = resp_data.get("data", {}) if resp_data else {}
                            new_task_id = None
                            
                            if isinstance(data, list) and len(data) > 0:
                                first_item = data[0]
                                if isinstance(first_item, dict):
                                    result_url = first_item.get("url") or first_item.get("b64_json")
                                    if result_url:
                                        safe_log(f"[{index}/{total_tasks}] 重新提交后直接返回结果")
                                        self._download_and_save_ai_image(img_path, result_url)
                                        with lock:
                                            completed_count += 1
                                            pending_count = len(self._pending_task_queue) if hasattr(self, '_pending_task_queue') else 0
                                            self._update_progress(completed_count, failed_count, total_tasks, pending_count)
                                        return
                            
                            if isinstance(data, dict):
                                task_ids = data.get("task_ids") or data.get("任务ids") or data.get("taskIds") or []
                                if task_ids:
                                    new_task_id = task_ids[0] if isinstance(task_ids, list) else task_ids
                                else:
                                    new_task_id = data.get("task_id") or data.get("taskId") or data.get("任务id")
                            
                            if not new_task_id:
                                new_task_id = resp_data.get("task_id") or resp_data.get("taskId") or resp_data.get("任务id")
                            
                            if new_task_id:
                                task_id = new_task_id
                                safe_log(f"[{index}/{total_tasks}] 重新提交成功，新任务ID: {task_id}")
                                continue
                            else:
                                raise Exception("重新提交未返回task_id")
                                
                        except Exception as submit_err:
                            raise Exception(f"重新提交失败: {submit_err}")
                    else:
                        with lock:
                            failed_count += 1
                            pending_count = len(self._pending_task_queue) if hasattr(self, '_pending_task_queue') else 0
                            self._update_progress(completed_count, failed_count, total_tasks, pending_count)
                        safe_log(f"任务失败: {os.path.basename(img_path)} - {error_str}")
                        self.msg_queue.put({"type": "ai_failed", "path": img_path, "error": error_str})
                        # 记录失败任务供重新提交
                        if hasattr(self, '_failed_task_list'):
                            self._failed_task_list.append({
                                "index": index,
                                "img_path": img_path,
                                "prompt": current_prompt,
                                "images_list": images_list,
                                "aspect_ratio": aspect_ratio,
                                "image_size": image_size,
                                "thinking_level": thinking_level,
                                "quality": quality,
                                "model": current_model
                            })
                        return

        try:
            self.log(f"📋 开始批量提交 {total} 个任务...")
            
            for i, img_path in enumerate(image_paths, 1):
                upload_and_submit(img_path, i)
            
            self.log(f"✅ 所有任务已提交，共 {len(task_queue)} 个任务在队列中")
            
            # 保存任务队列供重新提交使用
            self._pending_task_queue = list(task_queue)
            
            self.log(f"🔄 开始轮询任务状态...")
            
            poll_threads = []
            for task_info in task_queue:
                t = threading.Thread(target=poll_and_download, args=(task_info,), daemon=True)
                poll_threads.append(t)
                t.start()
            
            for t in poll_threads:
                t.join()

            # 最终统计
            with lock:
                final_pending = len(self._pending_task_queue) if hasattr(self, '_pending_task_queue') else 0
                final_failed = len(self._failed_task_list) if hasattr(self, '_failed_task_list') else 0
                final_remaining = final_pending + final_failed
            
            if final_remaining > 0:
                self.log(f"⚠️ 仍有 {final_remaining} 个任务未完成（进行中: {final_pending}, 已失败: {final_failed}）")
                self.log(f"📊 本次统计 - 成功: {completed_count}, 失败: {failed_count}, 未完成: {final_remaining}")
            else:
                self.log(f"🎉 所有 AI 优化任务已完成 - 成功: {completed_count}, 失败: {failed_count}")
            
            self.msg_queue.put({"type": "done"})
            
        except Exception as e:
            self.msg_queue.put({"type": "error", "content": str(e)})
        finally:
            self.msg_queue.put({"type": "ai_reset"})

    def _call_llm_for_prompt(self, img_path, api_key):
        """调用LLM分析图片并生成优化提示词"""
        import requests
        from PIL import Image
        
        # 读取图片
        img = Image.open(img_path)
        if img.mode in ("RGBA", "P", "CMYK", "LA"):
            img = img.convert("RGB")
        
        # 压缩图片用于LLM分析
        buffered = BytesIO()
        img.save(buffered, format="JPEG", quality=70, optimize=True)
        encoded = base64.b64encode(buffered.getvalue()).decode("utf-8")
        data_url = f"data:image/jpeg;base64,{encoded}"
        
        # 构建系统提示词
        system_prompt = """你是一位资深的外贸产品摄影师和AI修图专家。你的任务是根据产品图片，生成专业的图片优化提示词。

请根据以下要求生成提示词：
1. 分析图片中的产品特征
2. 生成适合AI图片优化模型的提示词
3. 提示词应包含：背景处理、清晰度提升、LOGO/水印处理、构图保持等要求
4. 提示词要简洁明确，适合直接用于图片优化

请直接输出提示词，不要包含其他解释。"""
        
        # 构建用户提示词
        user_content = "请分析这张产品图片，并生成优化提示词。"
        
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        
        payload = {
            "model": self.llm_model.get(),
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_content},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": data_url
                            }
                        }
                    ]
                }
            ],
            "max_tokens": 1000
        }
        
        resp = requests.post("https://api.ai6700.com/v1/chat/completions",
                           headers=headers, json=payload, timeout=30)
        
        if resp.status_code == 200:
            data = resp.json()
            generated_prompt = data.get("choices", [{}])[0].get("message", {}).get("content", "")
            return generated_prompt.strip() if generated_prompt else None
        else:
            raise Exception(f"LLM 调用失败 (HTTP {resp.status_code})")

    def _save_ai_image_data(self, img_path, data):
        dir_name = os.path.dirname(img_path)
        base_name = os.path.splitext(os.path.basename(img_path))[0]
        
        # 根据保存设置决定保存路径
        if self.save_location_mode.get() == "new_folder":
            folder_name = self.save_folder_name.get().strip()
            if not folder_name:
                folder_name = "AI优化"
            dir_name = os.path.join(dir_name, folder_name)
            os.makedirs(dir_name, exist_ok=True)
        
        suffix = self.file_name_suffix.get().strip()
        if not suffix:
            suffix = "Nano"
        prefix = f"{suffix} "
        
        existing_files = [f for f in os.listdir(dir_name) if f.startswith(f"{base_name}_{prefix}")]
        next_num = len(existing_files) + 1
        save_name = f"{base_name}_{prefix}{next_num}.png"
        save_path = os.path.join(dir_name, save_name)
        
        with open(save_path, "wb") as f:
            f.write(data)
        
        self.log(f"已保存: {save_name}")
        self.msg_queue.put({"type": "ai_done", "path": save_path})

    def _download_and_save_ai_image(self, img_path, url):
        # 检查是否已经下载保存过（重试场景下，第一次已成功）
        dir_name = os.path.dirname(img_path)
        base_name = os.path.splitext(os.path.basename(img_path))[0]
        
        if self.save_location_mode.get() == "new_folder":
            folder_name = self.save_folder_name.get().strip()
            if not folder_name:
                folder_name = "AI优化"
            dir_name = os.path.join(dir_name, folder_name)
        
        suffix = self.file_name_suffix.get().strip()
        if not suffix:
            suffix = "Nano"
        prefix = f"{suffix} "
        
        if os.path.exists(dir_name):
            existing_files = [f for f in os.listdir(dir_name) if f.startswith(f"{base_name}_{prefix}")]
            if existing_files:
                self.log(f"⏭️ 已存在: {existing_files[0]}，跳过重复下载")
                return
        
        max_download_retries = 3
        download_retry = 0
        last_error = ""
        
        while download_retry < max_download_retries:
            try:
                resp = requests.get(url, timeout=60)
                if resp.status_code == 200:
                    self._save_ai_image_data(img_path, resp.content)
                    return
                else:
                    last_error = f"下载失败 ({resp.status_code})"
            except Exception as e:
                last_error = str(e)
            
            download_retry += 1
            if download_retry < max_download_retries:
                self.log(f"下载失败，2秒后重试... ({download_retry}/{max_download_retries})")
                threading.Event().wait(2)
        
        raise Exception(f"下载优化后的图片失败（已重试{max_download_retries}次）: {last_error}")







    def delete_selected(self):
        """删除选中的文件或文件夹"""
        selected = list(self.selected_paths)
        if not selected:
            messagebox.showwarning("提示", "请先勾选要删除的文件或文件夹")
            return
        
        confirm = messagebox.askyesno("确认删除", f"确定要删除选中的 {len(selected)} 个项目吗？\n此操作不可恢复！")
        if not confirm:
            return
        
        deleted_count = 0
        failed_count = 0
        
        for path in selected:
            try:
                if os.path.isdir(path):
                    import shutil
                    shutil.rmtree(path)
                elif os.path.isfile(path):
                    os.remove(path)
                deleted_count += 1
                self.selected_paths.discard(path)
            except Exception as e:
                failed_count += 1
                self.log(f"删除失败: {os.path.basename(path)} - {e}")
        
        if deleted_count > 0:
            self.log(f"✅ 已删除 {deleted_count} 个项目")
            if failed_count > 0:
                self.log(f"⚠️ {failed_count} 个项目删除失败")
            self.refresh_tree(reset_page=True, clear_markers=False)
        else:
            messagebox.showwarning("提示", "删除失败，请检查文件是否被占用")

    def refresh_balance(self, silent=False):
        """查询并显示/隐藏算力余额"""
        api_key = self.yumai_api_key.get().strip()
        if not api_key:
            self.balance_label.config(text="💰 API余额: 未设置Key")
            if not silent:
                self._update_status("⚠️ 请先在设置中配置 API Key", is_error=True)
            return
        
        if self.balance_visible:
            self.balance_label.config(text="💰 API余额: --")
            self.balance_visible = False
            return
        
        self.balance_label.config(text="💰 API余额: 查询中...")
        
        import threading
        def query_balance():
            try:
                import requests
                headers = {
                    "Authorization": f"Bearer {api_key}"
                }
                resp = requests.get("https://api.lk888.ai/v1/skills/balance", 
                                  headers=headers, timeout=10)
                
                if resp.status_code == 200:
                    data = resp.json()
                    balance = data.get("balance", 0)
                    quota = data.get("api_key_quota", {})
                    limit = quota.get("limit", 0)
                    used = quota.get("used", 0)
                    remaining = quota.get("remaining", 0)
                    
                    self.balance_value = balance
                    self.api_key_quota = quota
                    
                    if limit > 0:
                        balance_text = f"💰 API余额: {remaining:.1f}"
                    else:
                        balance_text = f"💰 API余额: 无限制"
                    
                    self.balance_visible = True
                    self.root.after(0, lambda: self.balance_label.config(text=balance_text))
                    if not silent:
                        self._update_status(f"✅ 余额查询成功: {remaining:.1f} 算力")
                else:
                    error_msg = f"查询失败 (HTTP {resp.status_code})"
                    self.root.after(0, lambda: self.balance_label.config(text="💰 API余额: 查询失败"))
                    if not silent:
                        self._update_status(f"❌ {error_msg}", is_error=True)
                    
            except Exception as e:
                self.root.after(0, lambda: self.balance_label.config(text="💰 API余额: 网络错误"))
                if not silent:
                    self._update_status(f"❌ 余额查询失败: {e}", is_error=True)
        
        threading.Thread(target=query_balance, daemon=True).start()


    def open_ai_settings(self):
        ai_win = tk.Toplevel(self.root)
        ai_win.title("AI角色设置")
        ai_win.geometry("600x650")
        ai_win.configure(bg="#f5f5f5")
        ai_win.transient(self.root)
        ai_win.grab_set()
        
        try:
            btn_x = self.ai_settings_btn.winfo_rootx() + self.ai_settings_btn.winfo_width() + 5
            btn_y = self.ai_settings_btn.winfo_rooty() + (self.ai_settings_btn.winfo_height() // 2) - 325
            ai_win.geometry(f"+{btn_x}+{btn_y}")
        except:
            pass

        notebook = ttk.Notebook(ai_win)
        notebook.pack(fill="both", expand=True, padx=10, pady=10)

        role_types = ["通用图片", "自定义", "参考图生图"]
        text_widgets = {}
        
        for role_type in role_types:
            tab = ttk.Frame(notebook, padding="10")
            notebook.add(tab, text=role_type)
            
            inner = tk.Frame(tab, bg="#f5f5f5")
            inner.pack(fill="both", expand=True)
            
            tk.Label(inner, text=f"角色设定提示词 - {role_type}", bg="#f5f5f5", font=("Microsoft YaHei", 10, "bold")).pack(anchor="w", pady=(0, 10))
            
            role_text = tk.Text(inner, font=self.default_font, height=12, bd=1, relief="solid", padx=5, pady=5, wrap="word")
            role_text.pack(fill="both", expand=True, pady=(5, 10))
            role_text.insert("1.0", self.role_prompts.get(role_type, ""))
            text_widgets[role_type] = role_text
            
            if role_type == "参考图生图":
                ref_upload_frame = tk.Frame(inner, bg="#f5f5f5")
                ref_upload_frame.pack(fill="x", pady=(5, 5))
                tk.Label(ref_upload_frame, text="上传参考图（可多张）", bg="#f5f5f5", font=("Microsoft YaHei", 10, "bold")).pack(anchor="w")
                
                ref_btn_frame = tk.Frame(inner, bg="#f5f5f5")
                ref_btn_frame.pack(fill="x", pady=(5, 5))
                
                ref_upload_btn = self.create_rounded_button(ref_btn_frame, "选择参考图（可多选）", lambda: self.select_reference_image_for_settings(), bg="#333333", fg="white", width=150)
                ref_upload_btn.pack()
                
                ref_list_frame = tk.Frame(inner, bg="#ffffff", relief="solid", borderwidth=1)
                ref_list_frame.pack(fill="x", pady=(5, 5))
                
                ref_list_label = tk.Label(ref_list_frame, text="未选择参考图", bg="#ffffff", fg="#999999", font=self.default_font)
                ref_list_label.pack(pady=10)
                
                ref_list_container = tk.Frame(ref_list_frame, bg="#ffffff")
                ref_list_container.pack(fill="x", padx=10, pady=5)
                
                def refresh_ref_list():
                    for widget in ref_list_container.winfo_children():
                        widget.destroy()
                    ref_list_label.pack_forget()
                    ref_list_container.pack_forget()
                    
                    if hasattr(self, 'reference_image_paths') and self.reference_image_paths:
                        for i, path in enumerate(self.reference_image_paths, 1):
                            row_frame = tk.Frame(ref_list_container, bg="#ffffff")
                            row_frame.pack(fill="x", pady=2)
                            
                            idx_label = tk.Label(row_frame, text=f"{i}.", bg="#ffffff", fg="#666666", font=self.default_font, width=3, anchor="w")
                            idx_label.pack(side="left")
                            
                            name_label = tk.Label(row_frame, text=os.path.basename(path), bg="#ffffff", fg="#333333", font=self.default_font, anchor="w")
                            name_label.pack(side="left", fill="x", expand=True)
                            name_label.bind("<Double-Button-1>", lambda e, p=path: self._open_image(p))
                            
                            def make_delete_handler(img_idx):
                                def delete_handler():
                                    if hasattr(self, 'reference_image_paths') and img_idx < len(self.reference_image_paths):
                                        deleted_path = self.reference_image_paths.pop(img_idx)
                                        self.log(f"已删除参考图: {os.path.basename(deleted_path)}")
                                        refresh_ref_list()
                                return delete_handler
                            
                            delete_btn = tk.Button(row_frame, text="删除", bg="#ff4444", fg="white", font=("Microsoft YaHei", 9), 
                                                  relief="flat", padx=8, pady=2, cursor="hand2",
                                                  command=make_delete_handler(i - 1))
                            delete_btn.pack(side="right", padx=(5, 0))
                        
                        ref_list_container.pack(fill="x", padx=10, pady=5)
                    else:
                        ref_list_label.pack(pady=10)
                    ref_list_frame.update_idletasks()
                
                refresh_ref_list()
                
                self._refresh_ref_list_callback = refresh_ref_list
                
                def select_and_refresh():
                    self.select_reference_image_for_settings()
                    ai_win.after(200, refresh_ref_list)
                ref_upload_btn.config(command=select_and_refresh)

        def restore_defaults():
            current_tab = notebook.index(notebook.select())
            tab_text = notebook.tab(current_tab, "text")
            text_widgets[tab_text].delete("1.0", "end")
            text_widgets[tab_text].insert("1.0", self.role_prompts.get(tab_text, ""))
            self._update_status(f"💡 已恢复{tab_text}默认提示词")

        def save_all_settings():
            for role_type in role_types:
                new_prompt = text_widgets[role_type].get("1.0", "end-1c").strip()
                self.role_prompts[role_type] = new_prompt
            
            if self.ai_role_type.get() in self.role_prompts:
                self.ai_role.set(self.role_prompts[self.ai_role_type.get()])
            
            self.save_config()
            ai_win.destroy()
            self._update_status("✅ AI角色设置已保存")

        btn_frame = tk.Frame(ai_win, bg="#f5f5f5", padx=10, pady=10)
        btn_frame.pack(fill="x", side="bottom")

        btn_w = 80
        restore_btn = self.create_rounded_button(btn_frame, "恢复默认", restore_defaults, bg="#ffffff", width=btn_w)
        restore_btn.pack(side="right", padx=(0, 10))
        
        save_btn = self.create_rounded_button(btn_frame, "保存设定", save_all_settings, bg="#333333", fg="white", width=btn_w)
        save_btn.pack(side="right")

    def open_api_settings(self):
        api_win = tk.Toplevel(self.root)
        api_win.title("API 设置")
        api_win.geometry("620x650")
        api_win.configure(bg="#f5f5f5")
        api_win.transient(self.root)
        api_win.grab_set()

        try:
            btn_x = self.api_settings_btn.winfo_rootx()
            btn_y = self.api_settings_btn.winfo_rooty()
            api_win.geometry(f"+{btn_x}+{btn_y - 680}")
        except: pass

        main_canvas = tk.Canvas(api_win, bg="#f5f5f5", highlightthickness=0)
        scrollbar = ttk.Scrollbar(api_win, orient="vertical", command=main_canvas.yview)
        scrollable_frame = tk.Frame(main_canvas, bg="#f5f5f5")

        scrollable_frame.bind(
            "<Configure>",
            lambda e: main_canvas.configure(scrollregion=main_canvas.bbox("all"))
        )

        main_canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")
        main_canvas.configure(yscrollcommand=scrollbar.set)

        def _on_mousewheel(event):
            main_canvas.yview_scroll(int(-1*(event.delta/120)), "units")

        main_canvas.bind_all("<MouseWheel>", _on_mousewheel)

        notebook = ttk.Notebook(scrollable_frame)
        notebook.pack(fill="both", expand=True, padx=10, pady=10)

        api_tab = ttk.Frame(notebook, padding="10")
        notebook.add(api_tab, text="API 配置")
        
        oss_tab = ttk.Frame(notebook, padding="10")
        notebook.add(oss_tab, text="OSS 配置")

        self._build_api_tab(api_tab)
        self._build_oss_tab(oss_tab)

        main_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        def on_close():
            main_canvas.unbind_all("<MouseWheel>")
            api_win.destroy()
        api_win.protocol("WM_DELETE_WINDOW", on_close)

    def _build_api_tab(self, parent):
        inner = tk.Frame(parent, bg="#f5f5f5")
        inner.pack(fill="both", expand=True)
        
        key_group = tk.LabelFrame(inner, text="API 认证信息", bg="#f5f5f5", font=self.default_font, padx=10, pady=10)
        key_group.pack(fill="x", pady=5)

        def create_key_entry(parent, label, var):
            row = tk.Frame(parent, bg="#f5f5f5")
            row.pack(fill="x", pady=5)
            tk.Label(row, text=label, bg="#f5f5f5", font=self.default_font, width=15, anchor="w").pack(side="left")
            show_char = "" if self.show_api_key else "*"
            entry = tk.Entry(row, textvariable=var, font=self.default_font, bd=1, relief="solid", show=show_char)
            entry.pack(side="left", fill="x", expand=True, padx=5, ipady=2)
            return entry

        entries = []
        entries.append(create_key_entry(key_group, "YUMAI API Key:", self.yumai_api_key))

        def toggle_visibility():
            self.show_api_key = not self.show_api_key
            show_char = "" if self.show_api_key else "*"
            for e in entries:
                e.config(show=show_char)
            toggle_btn.config(text="隐藏 API KEY" if self.show_api_key else "查看 API KEY")

        toggle_btn = self.create_rounded_button(key_group, 
                                             "隐藏 API KEY" if self.show_api_key else "查看 API KEY", 
                                             toggle_visibility, bg="#ffffff", width=120)
        toggle_btn.pack(pady=5)

        retry_group = tk.LabelFrame(inner, text="OSS图片上传失败重试设置", bg="#f5f5f5", font=self.default_font, padx=10, pady=10)
        retry_group.pack(fill="x", pady=10)
        
        retry_row = tk.Frame(retry_group, bg="#f5f5f5")
        retry_row.pack(fill="x", pady=5)
        tk.Label(retry_row, text="上传失败重试次数:", bg="#f5f5f5", font=self.default_font, width=15, anchor="w").pack(side="left")
        
        retry_spinbox = tk.Spinbox(retry_row, from_=1, to=99, textvariable=self.retry_count, font=self.default_font, width=5, state="readonly")
        retry_spinbox.pack(side="left", padx=5)
        
        tk.Label(retry_row, text="(1-99次，图片上传到OSS失败时自动重试，默认3次)", bg="#f5f5f5", font=("Microsoft YaHei", 9), fg="#666666").pack(side="left", padx=(5, 0))

        ai_retry_group = tk.LabelFrame(inner, text="生图模型失败重试设置", bg="#f5f5f5", font=self.default_font, padx=10, pady=10)
        ai_retry_group.pack(fill="x", pady=10)
        
        ai_retry_row = tk.Frame(ai_retry_group, bg="#f5f5f5")
        ai_retry_row.pack(fill="x", pady=5)
        tk.Label(ai_retry_row, text="生图失败重试次数:", bg="#f5f5f5", font=self.default_font, width=15, anchor="w").pack(side="left")
        
        ai_retry_spinbox = tk.Spinbox(ai_retry_row, from_=1, to=99, textvariable=self.ai_retry_count, font=self.default_font, width=5, state="readonly")
        ai_retry_spinbox.pack(side="left", padx=5)
        
        tk.Label(ai_retry_row, text="(1-99次，生图任务失败时自动重试)", bg="#f5f5f5", font=("Microsoft YaHei", 9), fg="#666666").pack(side="left", padx=(5, 0))

        timeout_group = tk.LabelFrame(inner, text="生图任务超时设置", bg="#f5f5f5", font=self.default_font, padx=10, pady=10)
        timeout_group.pack(fill="x", pady=10)
        
        timeout_row = tk.Frame(timeout_group, bg="#f5f5f5")
        timeout_row.pack(fill="x", pady=5)
        tk.Label(timeout_row, text="超时时间(分钟):", bg="#f5f5f5", font=self.default_font, width=15, anchor="w").pack(side="left")
        
        timeout_spinbox = tk.Spinbox(timeout_row, from_=1, to=120, textvariable=self.ai_timeout_minutes, font=self.default_font, width=5, state="readonly")
        timeout_spinbox.pack(side="left", padx=5)
        
        tk.Label(timeout_row, text="(1-120分钟，超时后自动重新提交任务)", bg="#f5f5f5", font=("Microsoft YaHei", 9), fg="#666666").pack(side="left", padx=(5, 0))

        suffix_group = tk.LabelFrame(inner, text="文件名后缀设置", bg="#f5f5f5", font=self.default_font, padx=10, pady=10)
        suffix_group.pack(fill="x", pady=10)
        
        suffix_row = tk.Frame(suffix_group, bg="#f5f5f5")
        suffix_row.pack(fill="x", pady=5)
        tk.Label(suffix_row, text="文件名后缀:", bg="#f5f5f5", font=self.default_font, width=15, anchor="w").pack(side="left")
        
        suffix_entry = tk.Entry(suffix_row, textvariable=self.file_name_suffix, font=self.default_font, width=15, bd=1, relief="solid")
        suffix_entry.pack(side="left", padx=5)
        
        tk.Label(suffix_row, text="(默认 Nano，生成图片的文件名后缀，数字递增逻辑不变)", bg="#f5f5f5", font=("Microsoft YaHei", 9), fg="#666666").pack(side="left", padx=(5, 0))

        switch_group = tk.LabelFrame(inner, text="失败自动切换模型设置", bg="#f5f5f5", font=self.default_font, padx=10, pady=10)
        switch_group.pack(fill="x", pady=10)
        
        switch_row = tk.Frame(switch_group, bg="#f5f5f5")
        switch_row.pack(fill="x", pady=5)
        
        switch_check = tk.Checkbutton(switch_row, text="启用失败自动切换模型", variable=self.auto_switch_model, bg="#f5f5f5", font=self.default_font)
        switch_check.pack(side="left", padx=5)
        
        tk.Label(switch_row, text="(当前模型失败时，自动切换到备用模型)", bg="#f5f5f5", font=("Microsoft YaHei", 9), fg="#666666").pack(side="left", padx=(5, 0))
        
        fallback_frame = tk.Frame(switch_group, bg="#f5f5f5")
        fallback_frame.pack(fill="x", pady=(10, 5))
        
        tk.Label(fallback_frame, text="选择备用模型（按优先级排序）:", bg="#f5f5f5", font=self.default_font).pack(anchor="w")
        
        fallback_list_frame = tk.Frame(fallback_frame, bg="#ffffff", relief="solid", borderwidth=1)
        fallback_list_frame.pack(fill="x", pady=5)
        
        fallback_checkboxes = []
        
        image_models = [m for m in self.all_models if m not in ["gpt-5.4-nano"]]
        for i, model in enumerate(image_models, 1):
            row_frame = tk.Frame(fallback_list_frame, bg="#ffffff")
            row_frame.pack(fill="x", pady=2)
            
            var = tk.BooleanVar(value=model in self.fallback_models)
            chk = tk.Checkbutton(row_frame, text=f"{i}. {model}", variable=var, bg="#ffffff", font=self.default_font, anchor="w")
            chk.pack(side="left", padx=5)
            fallback_checkboxes.append((model, var))
        
        def update_fallback_models():
            self.fallback_models = [model for model, var in fallback_checkboxes if var.get()]
        
        switch_check.config(command=update_fallback_models)
        for _, var in fallback_checkboxes:
            var.trace_add("write", lambda *args: update_fallback_models())

        def save_api_settings():
            self.save_config()
            self._update_status("API 设置已保存")

        btn_w = 80
        save_btn = self.create_rounded_button(inner, "保存设置", save_api_settings, bg="#333333", fg="white", width=btn_w)
        save_btn.pack(side="right", pady=20)

    def _build_oss_tab(self, parent):
        parent.columnconfigure(1, weight=1)
        
        form_frame = tk.LabelFrame(parent, text="阿里云 OSS 配置", bg="#f5f5f5", font=self.default_font, padx=10, pady=10)
        form_frame.pack(fill="both", expand=True, pady=5)
        form_frame.columnconfigure(1, weight=1)

        oss_key_id_var = tk.StringVar(value=self.oss_manager.access_key_id)
        oss_key_secret_var = tk.StringVar(value=self.oss_manager.access_key_secret)
        oss_bucket_var = tk.StringVar(value=self.oss_manager.bucket_name)
        oss_endpoint_var = tk.StringVar(value=self.oss_manager.endpoint)

        def create_oss_entry(parent, label, var, show=False):
            row = tk.Frame(parent, bg="#f5f5f5")
            row.pack(fill="x", pady=5)
            tk.Label(row, text=label, bg="#f5f5f5", font=self.default_font, width=18, anchor="w").pack(side="left")
            show_char = "*" if show else ""
            entry = tk.Entry(row, textvariable=var, font=self.default_font, bd=1, relief="solid", show=show_char)
            entry.pack(side="left", fill="x", expand=True, padx=5, ipady=2)
            return entry

        create_oss_entry(form_frame, "Access Key ID:", oss_key_id_var)
        create_oss_entry(form_frame, "Access Key Secret:", oss_key_secret_var, show=True)
        create_oss_entry(form_frame, "Bucket 名称:", oss_bucket_var)
        create_oss_entry(form_frame, "Endpoint:", oss_endpoint_var)

        info_text = "提示：OSS 配置用于图片上传功能。配置后，AI 处理时会自动上传图片到 OSS 并获取 URL。"
        tk.Label(form_frame, text=info_text, bg="#f5f5f5", fg="#1976d2", font=self.default_font, wraplength=500).pack(pady=10)

        def save_oss_config():
            access_key_id = oss_key_id_var.get().strip()
            access_key_secret = oss_key_secret_var.get().strip()
            bucket_name = oss_bucket_var.get().strip()
            endpoint = oss_endpoint_var.get().strip()
            
            if not all([access_key_id, access_key_secret, bucket_name, endpoint]):
                messagebox.showwarning("警告", "请填写所有 OSS 配置项")
                return
            
            self.oss_manager.save_config(access_key_id, access_key_secret, bucket_name, endpoint)
            self._update_status("OSS 配置已保存")

        btn_frame = tk.Frame(form_frame, bg="#f5f5f5")
        btn_frame.pack(pady=10)
        save_btn = self.create_rounded_button(btn_frame, "保存 OSS 配置", save_oss_config, bg="#333333", fg="white", width=120)
        save_btn.pack()

    def log(self, msg, is_error=False):
        """通用的日志接口，支持跨线程调用"""
        if threading.current_thread() is threading.main_thread():
            self._safe_log(msg, is_error)
        else:
            self.msg_queue.put({"type": "log", "content": msg, "is_error": is_error})

    def _safe_log(self, msg, is_error=False):
        """主线程安全的日志更新"""
        self._update_status(f"📢 {msg}", is_error)
        self.log_text.insert("end", f"{msg}\n")
        self.log_text.see("end")

    def toggle_log(self):
        """切换日志面板显示/隐藏"""
        self.show_log = not self.show_log
        if self.show_log:
            self.log_panel.pack(side="bottom", fill="x")
            self.log_btn.config(text="隐藏日志", bg="#e0e0e0")
        else:
            self.log_panel.pack_forget()
            self.log_btn.config(text="查看日志", bg="#ffffff")

    def open_url(self, url):
        import webbrowser
        webbrowser.open(url)

    def open_output_dir(self):
        """打开当前文件所在的目录"""
        target_dir = ""
        source = self.source_path.get()
        
        if source:
            if os.path.isdir(source):
                target_dir = source
            else:
                target_dir = os.path.dirname(source)
        elif self.output_dir and os.path.exists(self.output_dir):
            target_dir = self.output_dir
            
        if target_dir:
            try:
                os.startfile(target_dir)
            except Exception as e:
                self._update_status(f"❌ 打开失败: {e}", is_error=True)
        else:
            self._update_status("⚠️ 没有可打开的目录")

    def start_task(self):
        path = self.source_path.get()
        sheet = self.selected_sheet.get()
        col = self.id_column.get()
        mode = self.save_mode.get()

        if not path:
            messagebox.showwarning("提示", "请先选择数据源")
            return
        
        if os.path.isdir(path):
            self._update_status("❌ 错误: 请选择Excel文件而非文件夹", is_error=True)
            return
            
        if not sheet:
            messagebox.showwarning("提示", "请选择工作表")
            return
            
        self.run_btn.config(state="disabled", text="正在处理...")
        self.refresh_btn.config(state="disabled")
        self.newly_added_paths.clear()
        self._update_status("正在初始化...")
        self.log("任务已启动...")
        
        threading.Thread(target=self.process, args=(path, sheet, col, mode), daemon=True).start()

    def process(self, path, sheet_name, col_str, mode):
        wb = None
        try:
            self.log(f"正在读取文件: {os.path.basename(path)}")
            
            col_idx = 0
            for c in col_str.upper():
                if 'A' <= c <= 'Z': col_idx = col_idx * 26 + (ord(c) - ord('A') + 1)
            if col_idx == 0: col_idx = 1
            
            # 性能核心：加载图片需要 read_only=False，但 data_only=True 加快值读取
            wb = load_workbook(path, data_only=True)
            ws = wb[sheet_name]
            
            self.log("正在扫描图片资源...")
            row_imgs = {}
            if hasattr(ws, '_images'):
                for img in ws._images:
                    try:
                        if not img.anchor: continue
                        row = (img.anchor._from.row + 1) if hasattr(img.anchor, '_from') else getattr(img.anchor, 'row', None)
                        if row is None: continue
                        
                        data = img.ref if isinstance(img.ref, bytes) else img._data()
                        if hasattr(data, 'read'): data = data.read()
                        
                        if data:
                            ext = img.format or 'png'
                            ext_lower = ext.lower()
                            
                            if ext_lower == 'mpo':
                                try:
                                    img_obj = Image.open(BytesIO(data))
                                    if img_obj.mode in ("RGBA", "P", "CMYK", "LA"):
                                        img_obj = img_obj.convert("RGB")
                                    output = BytesIO()
                                    img_obj.save(output, format="JPEG", quality=95)
                                    data = output.getvalue()
                                    ext = 'jpg'
                                except:
                                    ext = 'jpg'
                            
                            row_imgs.setdefault(row, []).append((data, ext))
                    except: continue

            if not row_imgs:
                self.msg_queue.put({"type": "log", "content": "提示: 未在选中的工作表中发现任何图片"})
                self.msg_queue.put({"type": "error", "content": "未找到图片"})
                return

            self.output_dir = os.path.dirname(path)
            
            rows = sorted(row_imgs.items())
            total = len(rows)
            
            self.log(f"找到 {total} 行包含图片，开始保存...")
            
            for i, (row, imgs) in enumerate(rows, 1):
                percent = (i / total) * 100
                self.msg_queue.put({"type": "progress", "percent": percent, "status": f"正在提取: {i}/{total} ({int(percent)}%)"})
                
                val = ws.cell(row=row, column=col_idx).value
                name = "".join(c if c.isalnum() or c in (' ', '-', '_') else '_' for c in str(val or "Unnamed")).strip()
                if not name: name = f"Row_{row}"

                # 保存文件
                if mode == "B": # 平铺模式
                    for idx, (d, ext) in enumerate(imgs, 1):
                        fname = f"{name}.{ext}" if len(imgs) == 1 else f"{name}_{idx}.{ext}"
                        with open(os.path.join(self.output_dir, fname), "wb") as f: f.write(d)
                else: # 归类模式
                    s_dir = os.path.join(self.output_dir, name)
                    os.makedirs(s_dir, exist_ok=True)
                    for idx, (d, ext) in enumerate(imgs, 1):
                        fname = f"{idx}.{ext}"
                        with open(os.path.join(s_dir, fname), "wb") as f: f.write(d)

                # 进度更新也通过队列
                if i % 20 == 0 or i == total:
                    self.msg_queue.put({
                        "type": "progress",
                        "value": (i / total) * 100,
                        "status": f"进度: {i}/{total}"
                    })

            self.msg_queue.put({"type": "log", "content": f"✅ 提取完成！共保存 {total} 行图片"})
            self.msg_queue.put({"type": "done"})
            
        except Exception as e:
            self.msg_queue.put({"type": "log", "content": f"发生错误: {e}"})
            self.msg_queue.put({"type": "error", "content": str(e)})
        finally:
            if wb: wb.close()

if __name__ == "__main__":
    try:
        root = tk.Tk()
        app = XiaoTuApp(root)
        root.mainloop()
    except KeyboardInterrupt:
        pass # 优雅退出，不显示报错信息
