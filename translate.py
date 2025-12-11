import os
import json
import aiohttp
import asyncio
import logging
import hmac
import hashlib
import base64
from datetime import datetime
from urllib.parse import urlencode, urlparse
from wsgiref.handlers import format_date_time
from aiogram import Router
from aiogram.types import Message
from aiogram.filters import Command
from dotenv import load_dotenv
from prompt import load_prompts

# Load environment variables
load_dotenv()

# Create a router for our translation commands
translate_router = Router()

# iFlyTek Spark credentials
SPARK_APP_ID = os.getenv("SPARK_APP_ID", "ga85dec0")
SPARK_API_KEY = os.getenv("SPARK_API_KEY", "de678bf7c5de503e4f7d7001fc94ebad")
SPARK_API_SECRET = os.getenv("SPARK_API_SECRET", "db634ebe904d25304963e04ad7b85d48")

# Spark API configuration for v3.5
SPARK_API_URL = "wss://spark-api.xf-yun.com/v3.5/chat"
SPARK_DOMAIN = "generalv3.5"

# Logger
logger = logging.getLogger(__name__)

# Helper function to convert entities to HTML tags
def text_with_entities_to_html(text, entities):
    if not entities:
        return text
   
    sorted_entities = sorted(entities, key=lambda e: e.offset)
    result = list(text)
   
    for entity in reversed(sorted_entities):
        start = entity.offset
        end = entity.offset + entity.length
       
        if entity.type == "bold":
            open_tag, close_tag = "<b>", "</b>"
        elif entity.type == "italic":
            open_tag, close_tag = "<i>", "</i>"
        elif entity.type == "underline":
            open_tag, close_tag = "<u>", "</u>"
        elif entity.type == "strikethrough":
            open_tag, close_tag = "<s>", "</s>"
        elif entity.type == "code":
            open_tag, close_tag = "<code>", "</code>"
        elif entity.type == "pre":
            open_tag, close_tag = "<pre>", "</pre>"
        elif entity.type == "text_link" and hasattr(entity, "url"):
            open_tag = f'<a href="{entity.url}">'
            close_tag = "</a>"
        elif entity.type in ("mention", "url"):
            continue
        else:
            continue
       
        result.insert(end, close_tag)
        result.insert(start, open_tag)
   
    return "".join(result)

# Generate authenticated WebSocket URL (fixed according to official standard)
def generate_auth_url():
    url_obj = urlparse(SPARK_API_URL)
    host = url_obj.netloc
    path = url_obj.path or "/chat"  # Ensure path is correct
    
    # Use timestamp for date (as per many official examples)
    timestamp = str(int(datetime.now().timestamp()))
    date = format_date_time(datetime.now().timestamp()).decode()  # RFC1123 format, but many examples use timestamp
    
    # Signature origin (exact as official docs)
    signature_origin = f"host: {host}\ndate: {date}\nGET {path} HTTP/1.1"
    
    signature_sha = hmac.new(
        SPARK_API_SECRET.encode('utf-8'),
        signature_origin.encode('utf-8'),
        digestmod=hashlib.sha256
    ).digest()
    signature_sha_base64 = base64.b64encode(signature_sha).decode('utf-8')
    
    authorization_origin = (
        f'api_key="{SPARK_API_KEY}", '
        f'algorithm="hmac-sha256", '
        f'headers="host date request-line", '
        f'signature="{signature_sha_base64}"'
    )
    authorization = base64.b64encode(authorization_origin.encode('utf-8')).decode('utf-8')
    
    params = {
        "authorization": authorization,
        "date": date,
        "host": host
    }
    return SPARK_API_URL + "?" + urlencode(params)

async def translate_text(text: str, prompt_index=None, parse_mode=None, entities=None, max_retries=3) -> tuple:
    retries = 0
    last_error = None
    
    while retries < max_retries:
        try:
            html_text = text
            if entities:
                html_text = text_with_entities_to_html(text, entities)
                parse_mode = "HTML"
            
            prompts = load_prompts()
            
            if prompt_index is not None and prompts and 0 <= prompt_index < len(prompts):
                prompt = prompts[prompt_index]
            else:
                prompt = "\n".join(prompts) if prompts else ""
            
            if entities:
                prompt += "\n\nIMPORTANT: This text contains HTML formatting tags. Please preserve ALL HTML tags (<b>, <i>, <a>, etc.) exactly as they appear in the original text. Only translate the text content, not the HTML tags.\n"
            
            user_content = f"{prompt}\n\nText to translate to Hindi: {html_text}"
            
            payload = {
                "header": {
                    "app_id": SPARK_APP_ID,
                    "uid": "user123"
                },
                "parameter": {
                    "chat": {
                        "domain": SPARK_DOMAIN,
                        "temperature": 0.5,
                        "max_tokens": 2048
                    }
                },
                "payload": {
                    "message": {
                        "text": [
                            {"role": "user", "content": user_content}
                        ]
                    }
                }
            }
            
            auth_url = generate_auth_url()
            logger.info(f"Connecting to: {auth_url}")
            
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
                async with session.ws_connect(auth_url) as ws:
                    await ws.send_json(payload)
                    
                    translated_text = ""
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            data = json.loads(msg.data)
                            header = data.get("header", {})
                            code = header.get("code", 0)
                            if code != 0:
                                last_error = f"Spark API error: {code} - {header.get('message', 'Unknown')}"
                                logger.warning(last_error)
                                break
                            
                            choices = data.get("payload", {}).get("choices", {})
                            text_parts = choices.get("text", [])
                            for part in text_parts:
                                translated_text += part.get("content", "")
                            
                            if choices.get("status") == 2:
                                translated_text = translated_text.strip()
                                
                                prefixes_to_remove = [
                                    "Here's the translation:",
                                    "Translation:",
                                    "Hindi translation:",
                                    "Translated text:",
                                    "Here is the Hindi translation:",
                                    "In Hindi:",
                                    "Hindi:"
                                ]
                                for prefix in prefixes_to_remove:
                                    lowered = translated_text.lower()
                                    plowered = prefix.lower()
                                    if lowered.startswith(plowered):
                                        translated_text = translated_text[len(prefix):].strip()
                                
                                return translated_text, parse_mode or "HTML"
                        
                        elif msg.type == aiohttp.WSMsgType.ERROR:
                            last_error = f"WebSocket error: {ws.exception()}"
                            logger.error(last_error)
                            break
                        
        except Exception as e:
            last_error = f"Translation failed: {str(e)}"
            logger.warning(f"Translation attempt {retries+1} failed: {last_error}")
        
        retries += 1
        if retries < max_retries:
            await asyncio.sleep(2 ** retries)
    
    return last_error or "Translation failed after retries", None

@translate_router.message(Command("tr"))
async def translate_command(message: Message):
    if not message.reply_to_message:
        await message.reply("Please reply to a message you want to translate.")
        return
   
    original_text = message.reply_to_message.text or message.reply_to_message.caption
    if not original_text:
        await message.reply("The replied message doesn't contain any text to translate.")
        return
   
    prompt_index = None
    command_parts = message.text.split()
    if len(command_parts) > 1 and command_parts[1].isdigit():
        prompt_index = int(command_parts[1]) - 1
   
    entities = getattr(message.reply_to_message, "entities", None) or getattr(message.reply_to_message, "caption_entities", None)
    
    translated_text, returned_parse_mode = await translate_text(
        original_text,
        prompt_index,
        "HTML",
        entities=entities
    )
   
    await message.reply(translated_text, parse_mode=returned_parse_mode)
