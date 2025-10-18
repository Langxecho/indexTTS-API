# IndexTTS API 中文文档

## 概述

IndexTTS API 是一个基于 FastAPI 的文本转语音（TTS）服务接口，支持情感控制和声音克隆功能。

## 服务器启动

### 启动命令

```bash
python indextts2_api.py [参数]
```

### 启动参数

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `--model_dir` | str | ./checkpoints | 模型检查点目录 |
| `-a, --bind_addr` | str | 127.0.0.1 | 服务绑定地址 |
| `-p, --port` | int | 9880 | 服务端口号 |
| `--fp16` | flag | False | 使用 FP16 加速推理（如果可用） |
| `--use_deepspeed` | flag | False | 使用 Deepspeed 加速（如果可用） |
| `--cuda_kernel` | flag | False | 使用 CUDA 内核加速（如果可用） |
| `--no_qwen_emo` | flag | False | 禁用 Qwen 情感模型（可节省约 2GB 显存，但文本情感提示将不可用） |

### 启动示例

```bash
# 基础启动
python indextts2_api.py

# 启用 FP16 加速并使用自定义端口
python indextts2_api.py --fp16 -p 8080

# 绑定到所有网络接口
python indextts2_api.py -a 0.0.0.0 -p 9880
```

---

## API 端点

### 1. TTS 语音合成接口

**支持两种请求方式：GET 和 POST**

#### 端点信息

- **URL**: `/tts`
- **方法**: `GET` 或 `POST`
- **返回**: 音频流（audio/wav 格式）

#### 请求参数

| 参数名 | 类型 | 必填 | 默认值 | 说明 |
|--------|------|------|--------|------|
| `text` | string | **是** | - | 需要合成的文本内容 |
| `ref_audio_path` | string | **是** | - | 参考音频路径（用于声音克隆） |
| `emo_text` | string | 否 | None | 情感文本描述（如"高兴"、"悲伤"等），设置为 "auto" 可自动从文本推断情感 |
| `emo_ref_audio_path` | string | 否 | None | 情感参考音频路径（用于情感克隆） |
| `top_k` | int | 否 | 30 | 采样时保留的最高概率词汇数量，范围 [1, 100]，值越小越稳定 |
| `top_p` | float | 否 | 0.8 | 核采样概率阈值，范围 [0.0, 1.0]，控制生成多样性 |
| `temperature` | float | 否 | 0.8 | 温度系数，范围 [0.1, 2.0]，值越高越随机 |
| `emo_alpha` | float | 否 | 0.7 | 情感强度系数，范围 [0.0, 1.0]，值越大情感越明显 |
| `emo_vec` | list | 否 | [] | 自定义情感向量（高级用法，与 emo_text 互斥） |
| `normalize_emo_vec` | bool | 否 | False | 是否归一化情感向量 |
| `speed_factor` | float | 否 | 1.0 | 语速系数，大于 1 加快，小于 1 减慢 |
| `seed` | int | 否 | -1 | 随机种子，-1 表示随机，固定值可复现结果 |
| `parallel_infer` | bool | 否 | True | 是否使用并行推理 |
| `repetition_penalty` | float | 否 | 10 | 重复惩罚系数，用于避免生成重复内容 |

#### GET 请求示例

```bash
curl "http://127.0.0.1:9880/tts?text=你好，欢迎使用IndexTTS&ref_audio_path=/path/to/reference.wav" -o output.wav
```

#### POST 请求示例（推荐）

**请求体 (JSON):**

```json
{
  "text": "你好，欢迎使用IndexTTS语音合成服务",
  "ref_audio_path": "/path/to/reference.wav",
  "emo_text": "auto",
  "top_k": 30,
  "top_p": 0.8,
  "temperature": 0.8,
  "emo_alpha": 0.7,
  "speed_factor": 1.0
}
```

**Python 请求示例:**

```python
import requests

url = "http://127.0.0.1:9880/tts"
data = {
    "text": "你好，欢迎使用IndexTTS语音合成服务",
    "ref_audio_path": "reference_audio.wav",
    "emo_text": "auto",
    "top_k": 30,
    "top_p": 0.8,
    "temperature": 0.8,
    "emo_alpha": 0.7
}

response = requests.post(url, json=data)
if response.status_code == 200:
    with open("output.wav", "wb") as f:
        f.write(response.content)
```

#### 响应

**成功响应 (200):**
- **Content-Type**: `audio/wav`
- **Body**: WAV 格式音频数据流

**失败响应 (400):**

```json
{
  "message": "错误描述",
  "Exception": "异常详情"
}
```

**可能的错误消息:**
- `"ref_audio_path is required"` - 缺少参考音频路径
- `"text is required"` - 缺少文本内容
- `"tts failed"` - TTS 合成失败

---

### 2. 控制接口

#### 端点信息

- **URL**: `/control`
- **方法**: `GET`
- **用途**: 控制服务器行为（重启/退出）

#### 请求参数

| 参数名 | 类型 | 必填 | 可选值 | 说明 |
|--------|------|------|--------|------|
| `command` | string | **是** | restart / exit | 控制命令 |

#### 请求示例

```bash
# 重启服务器
curl "http://127.0.0.1:9880/control?command=restart"

# 停止服务器
curl "http://127.0.0.1:9880/control?command=exit"
```

#### 响应

**失败响应 (400):**

```json
{
  "message": "command is required"
}
```

---

## 参数详解

### 情感控制参数

#### 1. emo_text（文本情感描述）

- **用途**: 通过文本描述控制合成语音的情感
- **使用方式**:
  - 设置为具体情感描述，如 "高兴"、"悲伤"、"愤怒" 等
  - 设置为 `"auto"` 时，模型会自动从输入文本推断情感
  - 设置为 `None` 或空字符串时不使用文本情感控制
- **注意**: 需要启用 Qwen 情感模型（不使用 `--no_qwen_emo` 参数）

#### 2. emo_ref_audio_path（情感参考音频）

- **用途**: 提供一段参考音频，从中提取情感特征应用到合成语音
- **优势**: 比文本描述更精确地控制情感表达
- **注意**: 如果同时提供了 `emo_text` 和 `emo_ref_audio_path`，参考音频的优先级更高

#### 3. emo_alpha（情感强度）

- **范围**: 0.0 ~ 1.0
- **说明**:
  - `0.0`: 不应用情感控制，使用参考音频的原始情感
  - `1.0`: 完全应用指定的情感
  - 中间值: 在参考情感和目标情感之间插值

#### 4. emo_vec（自定义情感向量）

- **用途**: 高级功能，直接提供情感向量控制情感
- **格式**: 浮点数列表，如 `[0.1, 0.2, ..., 0.5]`
- **注意**:
  - 当提供 `emo_vec` 时，`emo_text` 会被忽略
  - 建议配合 `normalize_emo_vec=True` 使用

### 生成质量参数

#### 1. top_k

- **范围**: 1 ~ 100
- **建议值**: 20 ~ 50
- **说明**: 值越小生成越稳定保守，值越大越多样但可能不稳定

#### 2. top_p

- **范围**: 0.0 ~ 1.0
- **建议值**: 0.7 ~ 0.95
- **说明**: 核采样阈值，控制生成的随机性

#### 3. temperature

- **范围**: 0.1 ~ 2.0
- **建议值**: 0.6 ~ 1.0
- **说明**:
  - 低温度（< 0.8）: 更稳定、更接近参考音频
  - 高温度（> 1.0）: 更多样、更有创造性但可能不稳定

#### 4. repetition_penalty

- **范围**: 1.0 ~ 20.0
- **默认值**: 10.0
- **说明**: 避免生成重复的音频片段，值越大越严格

### 其他参数

#### speed_factor（语速控制）

- **范围**: 0.5 ~ 2.0
- **说明**:
  - `< 1.0`: 减慢语速
  - `= 1.0`: 正常语速
  - `> 1.0`: 加快语速

#### seed（随机种子）

- **默认值**: -1（随机）
- **用途**: 固定随机种子可以让相同参数生成相同的音频，用于结果复现

---

## 使用建议

### 基础使用

对于简单的声音克隆，只需提供：
- `text`: 要合成的文本
- `ref_audio_path`: 参考音频路径

```json
{
  "text": "要合成的文本",
  "ref_audio_path": "reference.wav"
}
```

### 保持参考音频原始情感（推荐）

如果希望完全保持参考音频的说话风格和情感，不添加额外情绪：

```json
{
  "text": "要合成的文本",
  "ref_audio_path": "reference.wav",
  "emo_alpha": 0
}
```

或者不传递 `emo_text` 和 `emo_alpha` 参数（仅在 API 内部默认处理时）。

### 带情感控制

如果需要控制情感，推荐使用自动情感推断：

```json
{
  "text": "这真是太棒了！",
  "ref_audio_path": "reference.wav",
  "emo_text": "auto",
  "emo_alpha": 0.7
}
```

**注意**: 使用 `"emo_text": "auto"` 时，模型会自动分析文本情感（如愤怒、高兴等），可能导致语音情绪激动。如果不需要额外情感，建议设置 `emo_alpha: 0`。

### 高质量生成

对于追求高质量的场景，可以调整采样参数：

```json
{
  "text": "要合成的文本",
  "ref_audio_path": "reference.wav",
  "top_k": 20,
  "top_p": 0.75,
  "temperature": 0.7,
  "repetition_penalty": 12
}
```

### 固定结果

如果需要重复生成完全相同的结果，设置固定种子：

```json
{
  "text": "要合成的文本",
  "ref_audio_path": "reference.wav",
  "seed": 42
}
```

---

## 常见问题

### Q: 参考音频有什么要求？

A:
- 格式: 推荐 WAV 格式
- 时长: 建议 3-10 秒
- 质量: 音质越好，克隆效果越好
- 内容: 最好是清晰的语音，避免背景噪音

### Q: 如何选择合适的参数？

A:
- 初次使用建议使用默认参数
- 如果生成不稳定，降低 `temperature` 和 `top_p`
- 如果生成太单调，提高 `temperature`
- 如果有重复问题，提高 `repetition_penalty`

### Q: emo_text 支持哪些情感描述？

A: 可以使用自然语言描述，如：
- 中文: "高兴"、"悲伤"、"愤怒"、"平静"、"激动" 等
- 或直接使用 "auto" 让模型自动推断

### Q: 服务占用多少显存？

A:
- 完整模型（含 Qwen 情感）: 约 6-8GB
- 使用 `--no_qwen_emo`: 约 4-6GB
- 使用 `--fp16`: 可减少约 30-40% 显存占用

---

## 技术支持

如遇到问题，请检查：
1. 模型文件是否完整（checkpoints 目录）
2. 参考音频路径是否正确
3. 服务器日志中的错误信息

