"""表情(情緒)辨識:姿態模型的眼鼻關鍵點 → 轉正裁出人臉 → FER+ 分類 8 種表情。

模型:emotion-ferplus-8.onnx(ONNX Model Zoo,MIT 授權),輸入 64×64 灰階、像素值 0–255,
用 OpenCV DNN 執行,不需要額外套件。每張臉約 1 ms,同一個追蹤 id 的結果會做平滑,避免標籤閃爍。
注意:這只是「臉部表情」的分類,不代表內心真正的情緒;明顯的表情(笑、驚訝)最準。
"""
import logging
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("emotion")

# FER+ 輸出順序
CLASSES = ["neutral", "happiness", "surprise", "sadness", "anger", "disgust", "fear", "contempt"]
NAMES = {
    "zh-TW": ["平靜", "開心", "驚訝", "難過", "生氣", "厭惡", "害怕", "輕蔑"],
    "zh-CN": ["平静", "开心", "惊讶", "难过", "生气", "厌恶", "害怕", "轻蔑"],
    "en": ["Neutral", "Happy", "Surprised", "Sad", "Angry", "Disgusted", "Afraid", "Contempt"],
}
COLORS = [(200, 200, 200), (0, 220, 255), (255, 200, 0), (255, 120, 60),   # BGR
          (40, 40, 255), (60, 180, 60), (200, 80, 200), (120, 120, 255)]

NOSE, L_EYE, R_EYE, L_EAR, R_EAR, L_SHOULDER, R_SHOULDER = 0, 1, 2, 3, 4, 5, 6
SIZE = 64


class EmotionReader:
    def __init__(self, cfg: dict, root: Path):
        self.model_path = root / cfg.get("model", "emotion-ferplus-8.onnx")
        self.kpt_conf = float(cfg.get("kpt_conf", 0.5))
        self.min_eye_px = float(cfg.get("min_eye_px", 12))   # 眼距太小(太遠)不判斷
        self.smooth = float(cfg.get("smooth", 0.35))          # 新結果的權重,越小越穩
        self.max_faces = int(cfg.get("max_faces", 6))         # 每個影格最多判斷幾張臉(控制延遲)
        self.threads = int(cfg.get("threads", 16))            # FER+ 推論用的 CPU 執行緒數
        self.net = None
        self._ema: dict[int, np.ndarray] = {}

    def load(self):
        if self.net is None:
            if not self.model_path.exists():
                raise FileNotFoundError(
                    f"找不到情緒模型 {self.model_path.name},請執行 tools/prefetch_models.py")
            self.net = cv2.dnn.readNetFromONNX(str(self.model_path))
            self.net.setInput(np.zeros((1, 1, SIZE, SIZE), np.float32))
            self.net.forward()   # 暖機
        return self

    # ---------- 人臉定位與轉正 ----------
    def _align(self, gray, person):
        """用雙眼連線轉正、以眼距決定大小,直接輸出 64×64 的人臉。只處理看得到雙眼與鼻子的正臉。"""
        if (person[[NOSE, L_EYE, R_EYE], 2] < self.kpt_conf).any():
            return None, None
        le, re = person[L_EYE, :2], person[R_EYE, :2]
        a, b = (le, re) if le[0] < re[0] else (re, le)        # 畫面左邊的眼睛在前
        d = float(np.linalg.norm(b - a))
        if d < self.min_eye_px:
            return None, None
        mid = (a + b) / 2
        angle = float(np.degrees(np.arctan2(b[1] - a[1], b[0] - a[0])))
        # 臉的大小:轉頭或從下往上拍時眼距會被壓縮,所以同時參考雙耳距離與肩寬,取最大的估計
        ok = person[:, 2] >= self.kpt_conf
        side = 2.6 * d                                         # 正臉:臉寬約眼距的 2.6 倍
        cx = float((a[0] + b[0] + person[NOSE, 0]) / 3)
        if ok[L_EAR] and ok[R_EAR]:
            ears = person[[L_EAR, R_EAR], :2]
            side = max(side, 1.1 * float(np.linalg.norm(ears[0] - ears[1])))
            cx = float(ears[:, 0].mean() * 0.5 + cx * 0.5)
        if ok[L_SHOULDER] and ok[R_SHOULDER]:
            sw = float(np.linalg.norm(person[L_SHOULDER, :2] - person[R_SHOULDER, :2]))
            side = max(side, 0.4 * sw)
        cy = float(mid[1] + 0.15 * side)                       # 眼睛約在臉的上 35% 處
        M = cv2.getRotationMatrix2D((cx, cy), angle, SIZE / side)
        M[:, 2] += (SIZE / 2 - cx, SIZE / 2 - cy)
        face = cv2.warpAffine(gray, M, (SIZE, SIZE), flags=cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_REPLICATE)
        half = side / 2
        box = (int(cx - half), int(cy - half * 1.1), int(cx + half), int(cy + half * 1.1))
        return face, box

    def read(self, frame, kpts: np.ndarray | None, ids: list | None) -> list[dict]:
        """kpts: (N,17,3);ids: 每個人的追蹤 id(可為 None)。回傳每張可判斷的臉。"""
        if kpts is None or not len(kpts):
            return []
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces, metas = [], []
        for i, person in enumerate(kpts):
            face, box = self._align(gray, person)
            if face is None:
                continue
            faces.append(face)
            metas.append((box, ids[i] if ids and i < len(ids) else None))
        if not faces:
            return []
        logits = []
        # Ultralytics 會把 OpenCV 設成單執行緒(setNumThreads(0)),FER+ 會從 ~4 ms 變 ~30 ms;推論時暫時開多執行緒
        prev_threads = cv2.getNumThreads()
        cv2.setNumThreads(self.threads)
        try:
            for face in faces[:self.max_faces]:   # 模型的批次大小固定為 1,逐張推論
                self.net.setInput(face.astype(np.float32)[None, None])   # (1,1,64,64),0–255
                logits.append(self.net.forward().reshape(-1))
        finally:
            cv2.setNumThreads(prev_threads)
        metas = metas[:len(logits)]
        logits = np.stack(logits)
        e = np.exp(logits - logits.max(axis=1, keepdims=True))
        probs = e / e.sum(axis=1, keepdims=True)
        out = []
        for (box, tid), p in zip(metas, probs):
            if tid is not None:
                prev = self._ema.get(tid)
                p = p if prev is None else prev * (1 - self.smooth) + p * self.smooth
                self._ema[tid] = p
            k = int(p.argmax())
            out.append({"box": box, "id": tid, "cls": k, "conf": float(p[k])})
        if len(self._ema) > 100:
            self._ema.clear()
        return out

    def reset(self):
        self._ema.clear()
