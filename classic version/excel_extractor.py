import os
import threading
from io import BytesIO
from typing import Optional, Callable, Dict, Any, List, Tuple
from openpyxl import load_workbook
from PIL import Image


class ExcelExtractor:
    def __init__(self):
        self._running = False
        self._lock = threading.Lock()

    def extract_images(
        self,
        file_path: str,
        sheet_name: str,
        col_str: str,
        mode: str,
        output_dir: Optional[str] = None,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
        log_callback: Optional[Callable[[str, bool], None]] = None,
        done_callback: Optional[Callable[[], None]] = None,
        error_callback: Optional[Callable[[str], None]] = None,
    ):
        self._running = True
        wb = None

        try:
            self._emit_log(log_callback, f"正在读取文件: {os.path.basename(file_path)}", False)

            col_idx = 0
            for c in col_str.upper():
                if 'A' <= c <= 'Z':
                    col_idx = col_idx * 26 + (ord(c) - ord('A') + 1)
            if col_idx == 0:
                col_idx = 1

            wb = load_workbook(file_path, data_only=True)
            ws = wb[sheet_name]

            self._emit_log(log_callback, "正在扫描图片资源...", False)

            row_imgs: Dict[int, List[Tuple[bytes, str]]] = {}
            if hasattr(ws, '_images'):
                for img in ws._images:
                    try:
                        if not img.anchor:
                            continue
                        row = (img.anchor._from.row + 1) if hasattr(img.anchor, '_from') else getattr(img.anchor, 'row', None)
                        if row is None:
                            continue

                        data = img.ref if isinstance(img.ref, bytes) else img._data()
                        if hasattr(data, 'read'):
                            data = data.read()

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
                                except Exception:
                                    ext = 'jpg'

                            row_imgs.setdefault(row, []).append((data, ext))
                    except Exception:
                        continue

            if not row_imgs:
                self._emit_log(log_callback, "提示: 未在选中的工作表中发现任何图片", False)
                if error_callback:
                    error_callback("未找到图片")
                return

            target_dir = output_dir or os.path.dirname(file_path)
            rows = sorted(row_imgs.items())
            total = len(rows)

            self._emit_log(log_callback, f"找到 {total} 行包含图片，开始保存...", False)

            for i, (row, imgs) in enumerate(rows, 1):
                if not self._running:
                    break

                percent = (i / total) * 100
                if progress_callback:
                    progress_callback(i, total, f"正在提取: {i}/{total} ({int(percent)}%)")

                val = ws.cell(row=row, column=col_idx).value
                name = "".join(c if c.isalnum() or c in (' ', '-', '_') else '_' for c in str(val or "Unnamed")).strip()
                if not name:
                    name = f"Row_{row}"

                if mode == "B":
                    for idx, (d, ext) in enumerate(imgs, 1):
                        fname = f"{name}.{ext}" if len(imgs) == 1 else f"{name}_{idx}.{ext}"
                        with open(os.path.join(target_dir, fname), "wb") as f:
                            f.write(d)
                else:
                    s_dir = os.path.join(target_dir, name)
                    os.makedirs(s_dir, exist_ok=True)
                    for idx, (d, ext) in enumerate(imgs, 1):
                        fname = f"{idx}.{ext}"
                        with open(os.path.join(s_dir, fname), "wb") as f:
                            f.write(d)

                if i % 20 == 0 or i == total:
                    if progress_callback:
                        progress_callback(i, total, f"进度: {i}/{total}")

            self._emit_log(log_callback, f"✅ 提取完成！共保存 {total} 行图片", False)
            if done_callback:
                done_callback()

        except Exception as e:
            self._emit_log(log_callback, f"发生错误: {e}", True)
            if error_callback:
                error_callback(str(e))
        finally:
            if wb:
                wb.close()
            self._running = False

    def stop(self):
        self._running = False

    def _emit_log(self, callback: Optional[Callable[[str, bool], None]], message: str, is_error: bool):
        if callback:
            callback(message, is_error)
