#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IndexTTS 批量文本转语音脚本

功能：
- 批量读取文件夹中的所有 txt 文件
- 调用 IndexTTS API 将每个文本转换为语音
- 支持自定义参数配置
- 自动重试失败的任务
- 断点续传功能（支持中断后继续）
- 详细的时间记录和统计
- 生成处理报告

使用方法：
    python batch_tts.py --input_dir ./texts --output_dir ./outputs --ref_audio reference.wav

作者：Claude Code
版本：2.0.0
"""

import os
import sys
import json
import time
import argparse
import logging
import hashlib
from pathlib import Path
from typing import List, Dict, Tuple, Set
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

import requests
from tqdm import tqdm


# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('batch_tts.log', encoding='utf-8'),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)


class BatchTTSProcessor:
    """批量 TTS 处理器（支持断点续传）"""

    def __init__(
        self,
        api_url: str = "http://127.0.0.1:9880/tts",
        ref_audio_path: str = None,
        max_workers: int = 1,
        retry_times: int = 3,
        timeout: int = 300,
        resume: bool = True,
        progress_file: str = None
    ):
        """
        初始化批量处理器

        参数:
            api_url: API 地址
            ref_audio_path: 参考音频路径
            max_workers: 最大并发数（建议为1，避免显存不足）
            retry_times: 失败重试次数
            timeout: 请求超时时间（秒）
            resume: 是否启用断点续传
            progress_file: 进度文件路径
        """
        self.api_url = api_url
        self.ref_audio_path = ref_audio_path
        self.max_workers = max_workers
        self.retry_times = retry_times
        self.timeout = timeout
        self.resume = resume
        self.progress_file = progress_file
        self.results = []
        self.completed_files: Set[str] = set()
        self.start_time = None
        self.end_time = None

        # 验证 API 是否可用
        self._check_api_availability()

    def _check_api_availability(self):
        """检查 API 是否可用"""
        try:
            response = requests.get(
                self.api_url.replace("/tts", "/"),
                timeout=5
            )
            logger.info(f"API 服务连接成功: {self.api_url}")
        except Exception as e:
            logger.warning(f"无法连接到 API 服务: {e}")
            logger.warning("请确保 indextts2_api.py 服务已启动")

    def _get_file_hash(self, file_path: Path) -> str:
        """
        计算文件的唯一标识（用于断点续传）

        参数:
            file_path: 文件路径

        返回:
            文件的 MD5 哈希值
        """
        return hashlib.md5(str(file_path).encode()).hexdigest()

    def _load_progress(self):
        """加载之前的进度"""
        if not self.resume or not self.progress_file:
            return

        if os.path.exists(self.progress_file):
            try:
                with open(self.progress_file, 'r', encoding='utf-8') as f:
                    progress_data = json.load(f)
                    self.completed_files = set(progress_data.get('completed_files', []))
                    self.results = progress_data.get('results', [])

                    if self.completed_files:
                        logger.info(f"从断点恢复：已完成 {len(self.completed_files)} 个文件")
            except Exception as e:
                logger.warning(f"无法加载进度文件: {e}，将从头开始")
                self.completed_files = set()
                self.results = []

    def _save_progress(self, result: Dict = None):
        """
        保存当前进度

        参数:
            result: 新完成的任务结果
        """
        if not self.resume or not self.progress_file:
            return

        try:
            if result:
                self.results.append(result)
                if result['success']:
                    file_hash = self._get_file_hash(Path(result['input_file']))
                    self.completed_files.add(file_hash)

            progress_data = {
                'completed_files': list(self.completed_files),
                'results': self.results,
                'last_update': datetime.now().isoformat()
            }

            # 写入临时文件，然后重命名（原子操作）
            temp_file = self.progress_file + '.tmp'
            with open(temp_file, 'w', encoding='utf-8') as f:
                json.dump(progress_data, f, ensure_ascii=False, indent=2)

            # Windows 需要先删除目标文件
            if os.path.exists(self.progress_file):
                os.remove(self.progress_file)
            os.rename(temp_file, self.progress_file)

        except Exception as e:
            logger.warning(f"无法保存进度: {e}")

    def scan_text_files(self, input_dir: str) -> List[Path]:
        """
        扫描输入目录中的所有 txt 文件

        参数:
            input_dir: 输入目录路径

        返回:
            txt 文件路径列表
        """
        input_path = Path(input_dir)

        if not input_path.exists():
            raise FileNotFoundError(f"输入目录不存在: {input_dir}")

        txt_files = list(input_path.glob("**/*.txt"))

        if not txt_files:
            raise ValueError(f"在 {input_dir} 中未找到任何 txt 文件")

        logger.info(f"找到 {len(txt_files)} 个 txt 文件")
        return txt_files

    def read_text_file(self, file_path: Path) -> str:
        """
        读取文本文件内容

        参数:
            file_path: 文件路径

        返回:
            文件内容
        """
        try:
            # 尝试多种编码格式
            for encoding in ['utf-8', 'gbk', 'gb2312', 'utf-8-sig']:
                try:
                    with open(file_path, 'r', encoding=encoding) as f:
                        content = f.read().strip()
                        if content:
                            return content
                except UnicodeDecodeError:
                    continue

            logger.error(f"无法读取文件 {file_path}，尝试了多种编码格式")
            return None

        except Exception as e:
            logger.error(f"读取文件 {file_path} 时出错: {e}")
            return None

    def synthesize_speech(
        self,
        text: str,
        output_path: str,
        tts_params: Dict = None
    ) -> Tuple[bool, str]:
        """
        调用 API 合成语音

        参数:
            text: 要合成的文本
            output_path: 输出音频路径
            tts_params: TTS 参数字典

        返回:
            (是否成功, 错误消息)
        """
        if not text:
            return False, "文本为空"

        # 默认参数
        default_params = {
            "text": text,
            "ref_audio_path": self.ref_audio_path,
            "emo_text": "auto",
            "top_k": 30,
            "top_p": 0.8,
            "temperature": 0.8,
            "emo_alpha": 0.7,
            "speed_factor": 1.0,
            "repetition_penalty": 10
        }

        # 合并用户自定义参数
        if tts_params:
            default_params.update(tts_params)

        # 移除值为 None 的参数（API 不接受 null 值）
        default_params = {k: v for k, v in default_params.items() if v is not None}

        # 重试机制
        for attempt in range(self.retry_times):
            try:
                response = requests.post(
                    self.api_url,
                    json=default_params,
                    timeout=self.timeout
                )

                if response.status_code == 200:
                    # 保存音频文件
                    os.makedirs(os.path.dirname(output_path), exist_ok=True)
                    with open(output_path, 'wb') as f:
                        f.write(response.content)
                    return True, None
                else:
                    error_msg = response.json().get('message', 'Unknown error')
                    if attempt < self.retry_times - 1:
                        logger.warning(f"请求失败 (尝试 {attempt + 1}/{self.retry_times}): {error_msg}")
                        time.sleep(2 ** attempt)  # 指数退避
                        continue
                    else:
                        return False, error_msg

            except requests.Timeout:
                if attempt < self.retry_times - 1:
                    logger.warning(f"请求超时 (尝试 {attempt + 1}/{self.retry_times})")
                    time.sleep(2 ** attempt)
                    continue
                else:
                    return False, "请求超时"

            except Exception as e:
                if attempt < self.retry_times - 1:
                    logger.warning(f"请求异常 (尝试 {attempt + 1}/{self.retry_times}): {e}")
                    time.sleep(2 ** attempt)
                    continue
                else:
                    return False, str(e)

        return False, "达到最大重试次数"

    def process_single_file(
        self,
        txt_file: Path,
        output_dir: str,
        input_dir: str,
        tts_params: Dict = None
    ) -> Dict:
        """
        处理单个文本文件

        参数:
            txt_file: 文本文件路径
            output_dir: 输出目录
            input_dir: 输入目录（用于计算相对路径）
            tts_params: TTS 参数

        返回:
            处理结果字典
        """
        result = {
            "input_file": str(txt_file),
            "success": False,
            "output_file": None,
            "error": None,
            "duration": 0,
            "start_time": datetime.now().isoformat(),
            "end_time": None
        }

        start_time = time.time()

        try:
            # 检查是否已完成（断点续传）
            file_hash = self._get_file_hash(txt_file)
            if file_hash in self.completed_files:
                logger.debug(f"跳过已完成文件: {txt_file.name}")
                result["success"] = True
                result["error"] = "已完成（跳过）"
                result["duration"] = 0
                result["end_time"] = result["start_time"]
                return result

            # 读取文本内容
            text = self.read_text_file(txt_file)
            if not text:
                result["error"] = "无法读取文件或文件为空"
                result["end_time"] = datetime.now().isoformat()
                return result

            # 计算输出路径（保持目录结构）
            relative_path = txt_file.relative_to(input_dir)
            output_file = Path(output_dir) / relative_path.with_suffix('.wav')

            # 合成语音
            success, error = self.synthesize_speech(
                text=text,
                output_path=str(output_file),
                tts_params=tts_params
            )

            result["success"] = success
            result["output_file"] = str(output_file) if success else None
            result["error"] = error
            result["duration"] = time.time() - start_time
            result["end_time"] = datetime.now().isoformat()

            if success:
                logger.info(f"✓ 成功: {txt_file.name} -> {output_file.name} ({result['duration']:.2f}s)")
            else:
                logger.error(f"✗ 失败: {txt_file.name} - {error}")

        except Exception as e:
            result["error"] = str(e)
            result["duration"] = time.time() - start_time
            result["end_time"] = datetime.now().isoformat()
            logger.error(f"✗ 异常: {txt_file.name} - {e}")

        return result

    def process_batch(
        self,
        input_dir: str,
        output_dir: str,
        tts_params: Dict = None
    ) -> List[Dict]:
        """
        批量处理文本文件（支持断点续传）

        参数:
            input_dir: 输入目录
            output_dir: 输出目录
            tts_params: TTS 参数

        返回:
            处理结果列表
        """
        # 记录开始时间
        self.start_time = datetime.now()

        # 加载之前的进度
        self._load_progress()

        # 扫描文件
        txt_files = self.scan_text_files(input_dir)

        # 过滤掉已完成的文件
        if self.completed_files:
            remaining_files = [
                f for f in txt_files
                if self._get_file_hash(f) not in self.completed_files
            ]
            skipped_count = len(txt_files) - len(remaining_files)
            if skipped_count > 0:
                logger.info(f"跳过 {skipped_count} 个已完成的文件")
            txt_files = remaining_files

        if not txt_files:
            logger.info("所有文件已处理完成！")
            return self.results

        # 创建输出目录
        os.makedirs(output_dir, exist_ok=True)

        logger.info(f"开始批量处理，共 {len(txt_files)} 个文件")
        logger.info(f"并发数: {self.max_workers}")
        logger.info(f"输出目录: {output_dir}")
        logger.info(f"开始时间: {self.start_time.strftime('%Y-%m-%d %H:%M:%S')}")
        logger.info("-" * 80)

        # 使用线程池处理（建议 max_workers=1 避免显存问题）
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            # 提交所有任务
            future_to_file = {
                executor.submit(
                    self.process_single_file,
                    txt_file,
                    output_dir,
                    input_dir,
                    tts_params
                ): txt_file
                for txt_file in txt_files
            }

            # 使用 tqdm 显示进度
            with tqdm(total=len(txt_files), desc="处理进度") as pbar:
                for future in as_completed(future_to_file):
                    result = future.result()
                    # 立即保存进度
                    self._save_progress(result)
                    pbar.update(1)

        # 记录结束时间
        self.end_time = datetime.now()

        return self.results

    def generate_report(self, output_dir: str):
        """
        生成处理报告（包含详细时间统计）

        参数:
            output_dir: 输出目录
        """
        if not self.results:
            logger.warning("没有可用的处理结果")
            return

        total = len(self.results)
        success = sum(1 for r in self.results if r["success"] and r.get("error") != "已完成（跳过）")
        skipped = sum(1 for r in self.results if r.get("error") == "已完成（跳过）")
        failed = total - success - skipped
        total_duration = sum(r["duration"] for r in self.results)

        # 计算总运行时间
        if self.start_time and self.end_time:
            total_elapsed = self.end_time - self.start_time
            total_elapsed_seconds = total_elapsed.total_seconds()
            estimated_completion = "N/A"
        else:
            total_elapsed_seconds = total_duration
            total_elapsed = timedelta(seconds=total_elapsed_seconds)
            estimated_completion = "N/A"

        # 格式化时间
        def format_duration(seconds):
            """格式化时间为易读格式"""
            if seconds < 60:
                return f"{seconds:.2f}秒"
            elif seconds < 3600:
                minutes = int(seconds // 60)
                secs = seconds % 60
                return f"{minutes}分{secs:.1f}秒"
            else:
                hours = int(seconds // 3600)
                minutes = int((seconds % 3600) // 60)
                secs = seconds % 60
                return f"{hours}小时{minutes}分{secs:.0f}秒"

        report = {
            "summary": {
                "total": total,
                "success": success,
                "skipped": skipped,
                "failed": failed,
                "success_rate": f"{(success / (total - skipped) * 100) if (total - skipped) > 0 else 0:.2f}%",
                "total_processing_time": f"{total_duration:.2f}s",
                "total_processing_time_formatted": format_duration(total_duration),
                "total_elapsed_time": f"{total_elapsed_seconds:.2f}s",
                "total_elapsed_time_formatted": format_duration(total_elapsed_seconds),
                "average_duration": f"{total_duration / (total - skipped) if (total - skipped) > 0 else 0:.2f}s",
                "start_time": self.start_time.isoformat() if self.start_time else None,
                "end_time": self.end_time.isoformat() if self.end_time else None,
            },
            "details": self.results
        }

        # 保存 JSON 报告
        report_path = os.path.join(output_dir, "batch_tts_report.json")
        with open(report_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)

        # 打印摘要
        logger.info("\n" + "=" * 80)
        logger.info("处理完成！统计信息：")
        logger.info("-" * 80)
        logger.info(f"总文件数: {total}")
        logger.info(f"成功: {success}")
        if skipped > 0:
            logger.info(f"跳过（已完成）: {skipped}")
        logger.info(f"失败: {failed}")
        logger.info(f"成功率: {report['summary']['success_rate']}")
        logger.info("-" * 80)
        logger.info(f"开始时间: {self.start_time.strftime('%Y-%m-%d %H:%M:%S') if self.start_time else 'N/A'}")
        logger.info(f"结束时间: {self.end_time.strftime('%Y-%m-%d %H:%M:%S') if self.end_time else 'N/A'}")
        logger.info(f"总运行时间: {report['summary']['total_elapsed_time_formatted']}")
        logger.info(f"实际处理时间: {report['summary']['total_processing_time_formatted']}")
        logger.info(f"平均处理时间: {report['summary']['average_duration']}")
        logger.info("-" * 80)
        logger.info(f"详细报告: {report_path}")
        logger.info("=" * 80)

        # 列出失败的文件
        if failed > 0:
            logger.warning("\n失败的文件：")
            for r in self.results:
                if not r["success"] and r.get("error") != "已完成（跳过）":
                    logger.warning(f"  - {r['input_file']}: {r['error']}")


def main():
    """主函数"""
    parser = argparse.ArgumentParser(
        description="IndexTTS 批量文本转语音工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  # 基础使用
  python batch_tts.py --input_dir ./texts --output_dir ./outputs --ref_audio reference.wav

  # 自定义参数
  python batch_tts.py --input_dir ./texts --output_dir ./outputs --ref_audio reference.wav --temperature 0.7 --top_p 0.75

  # 指定 API 地址
  python batch_tts.py --input_dir ./texts --output_dir ./outputs --ref_audio reference.wav --api_url http://192.168.1.100:9880/tts
        """
    )

    # 必需参数
    parser.add_argument(
        "--input_dir",
        type=str,
        required=True,
        help="输入文件夹路径（包含 txt 文件）"
    )
    parser.add_argument(
        "--output_dir",
        type=str,
        required=True,
        help="输出文件夹路径（保存音频文件）"
    )
    parser.add_argument(
        "--ref_audio",
        type=str,
        required=True,
        help="参考音频路径（用于声音克隆）"
    )

    # 可选参数 - 服务配置
    parser.add_argument(
        "--api_url",
        type=str,
        default="http://127.0.0.1:9880/tts",
        help="API 地址（默认: http://127.0.0.1:9880/tts）"
    )
    parser.add_argument(
        "--max_workers",
        type=int,
        default=1,
        help="最大并发数（默认: 1，建议不要超过1以避免显存不足）"
    )
    parser.add_argument(
        "--retry_times",
        type=int,
        default=3,
        help="失败重试次数（默认: 3）"
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="请求超时时间（秒，默认: 300）"
    )
    parser.add_argument(
        "--no_resume",
        action="store_true",
        help="禁用断点续传功能，从头开始处理"
    )
    parser.add_argument(
        "--progress_file",
        type=str,
        default=None,
        help="进度文件路径（默认: <output_dir>/.progress.json）"
    )

    # 可选参数 - TTS 配置
    parser.add_argument(
        "--emo_text",
        type=str,
        default="auto",
        help="情感文本描述（默认: auto，使用 'none' 禁用情感控制）"
    )
    parser.add_argument(
        "--disable_emotion",
        action="store_true",
        help="完全禁用情感控制，使用参考音频的原始情感"
    )
    parser.add_argument(
        "--emo_ref_audio",
        type=str,
        default=None,
        help="情感参考音频路径（可选）"
    )
    parser.add_argument(
        "--top_k",
        type=int,
        default=30,
        help="采样 top_k 参数（默认: 30）"
    )
    parser.add_argument(
        "--top_p",
        type=float,
        default=0.8,
        help="采样 top_p 参数（默认: 0.8）"
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.8,
        help="采样温度（默认: 0.8）"
    )
    parser.add_argument(
        "--emo_alpha",
        type=float,
        default=0.7,
        help="情感强度（默认: 0.7）"
    )
    parser.add_argument(
        "--speed_factor",
        type=float,
        default=1.0,
        help="语速系数（默认: 1.0）"
    )
    parser.add_argument(
        "--repetition_penalty",
        type=float,
        default=10.0,
        help="重复惩罚（默认: 10.0）"
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=-1,
        help="随机种子（默认: -1，随机）"
    )

    args = parser.parse_args()

    # 将相对路径转换为绝对路径
    args.ref_audio = os.path.abspath(args.ref_audio)

    # 验证参考音频是否存在
    if not os.path.exists(args.ref_audio):
        logger.error(f"参考音频不存在: {args.ref_audio}")
        sys.exit(1)

    logger.info(f"使用参考音频: {args.ref_audio}")

    # 处理情感控制
    if args.disable_emotion:
        logger.info("情感控制已禁用，将使用参考音频的原始情感")
        emo_text_value = None
        emo_alpha_value = 0.0
    else:
        # 处理 'none' 字符串
        emo_text_value = None if args.emo_text.lower() == 'none' else args.emo_text
        emo_alpha_value = args.emo_alpha

    # 构建 TTS 参数
    tts_params = {
        "emo_text": emo_text_value,
        "top_k": args.top_k,
        "top_p": args.top_p,
        "temperature": args.temperature,
        "emo_alpha": emo_alpha_value,
        "speed_factor": args.speed_factor,
        "repetition_penalty": args.repetition_penalty,
        "seed": args.seed
    }

    if args.emo_ref_audio:
        # 同样转换情感参考音频为绝对路径
        args.emo_ref_audio = os.path.abspath(args.emo_ref_audio)
        tts_params["emo_ref_audio_path"] = args.emo_ref_audio

    # 设置进度文件路径
    if args.progress_file:
        progress_file = args.progress_file
    else:
        progress_file = os.path.join(args.output_dir, ".progress.json")

    # 创建处理器
    processor = BatchTTSProcessor(
        api_url=args.api_url,
        ref_audio_path=args.ref_audio,
        max_workers=args.max_workers,
        retry_times=args.retry_times,
        timeout=args.timeout,
        resume=not args.no_resume,
        progress_file=progress_file
    )

    # 执行批量处理
    try:
        processor.process_batch(
            input_dir=args.input_dir,
            output_dir=args.output_dir,
            tts_params=tts_params
        )

        # 生成报告
        processor.generate_report(args.output_dir)

    except KeyboardInterrupt:
        logger.warning("\n用户中断操作")
        sys.exit(1)
    except Exception as e:
        logger.error(f"批量处理失败: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
