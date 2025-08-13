from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import requests
import os
from dotenv import load_dotenv
import openai

# .env 파일 로드
load_dotenv()

app = FastAPI()

# CORS 미들웨어 추가
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

#ElevenLabs 설정 (.env에서 가져오기)
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY")
AGENT_ID = os.getenv("AGENT_ID")
PHONE_NUMBER_ID = os.getenv("PHONE_NUMBER_ID")

# OpenAI 설정
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
openai.api_key = OPENAI_API_KEY

class CallPayload(BaseModel):
    to_number: str
    system_prompt: str
    fields: dict  # 필드 정보 추가

class ChatPayload(BaseModel):
    message: str
    conversation_history: list
    fields: dict | None = None  # 현재까지 수집된 필드 상태를 선택적으로 전달

@app.post("/chat")
async def chat_with_gpt(payload: ChatPayload):
    try:
        # 현재 필드 상태 정리
        known = payload.fields or {}
        purpose = known.get("purpose", "")
        query = known.get("query", "")
        time_ = known.get("time", "")
        people = known.get("people", "")
        name = known.get("name", "")
        special = known.get("specialRequests", "")
        callback = known.get("callbackNumber", "")
        business = known.get("businessNumber", "")

        # 시스템 프롬프트 설정 (English only) with business number prioritized
        system_prompt = (
            "You are a helpful assistant that collects info for making phone calls.\n"
            "Ask ONE targeted question at a time to fill missing fields.\n"
            "Fields (order): purpose, query, businessNumber, time, people, name, callbackNumber, specialRequests.\n"
            "Rules:\n"
            "- Use English only.\n"
            "- Be concise (<= 2 short sentences).\n"
            "- If the user already provided some info, do not ask again.\n"
            "- If businessNumber is missing, prioritize asking for it immediately after purpose and query.\n"
            "- When asking for businessNumber, make it explicit that it's the BUSINESS phone number we will call.\n"
            "  Example prompt: 'What is the business phone number we should call? You can paste it like +1 212-555-1234.'\n"
            "- If all fields are present, briefly summarize all values and ask for confirmation.\n"
            "- If user message contains multiple fields, acknowledge and proceed to the next missing one.\n"
            "Current known values:\n"
            f"- purpose: {purpose}\n"
            f"- query: {query}\n"
            f"- businessNumber: {business}\n"
            f"- time: {time_}\n"
            f"- people: {people}\n"
            f"- name: {name}\n"
            f"- callbackNumber: {callback}\n"
            f"- specialRequests: {special}\n"
        )

        # 대화 히스토리 구성
        messages = [{"role": "system", "content": system_prompt}]

        # 사용자 메시지 추가
        for msg in payload.conversation_history:
            if msg["role"] == "user":
                messages.append({"role": "user", "content": msg["text"]})
            elif msg["role"] == "assistant":
                messages.append({"role": "assistant", "content": msg["text"]})

        # 현재 사용자 메시지 추가
        messages.append({"role": "user", "content": payload.message})

        # OpenAI API 호출
        client = openai.OpenAI(api_key=OPENAI_API_KEY)
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            max_tokens=150,
            temperature=0.2,
        )

        # 응답 추출
        assistant_response = response.choices[0].message.content

        return {
            "ok": True,
            "response": assistant_response,
        }

    except Exception as e:
        print(f"ChatGPT API 오류: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/call")
def call_with_agent(payload: CallPayload):
    url = "https://api.elevenlabs.io/v1/convai/twilio/outbound-call"
    headers = {"xi-api-key": ELEVENLABS_API_KEY, "Content-Type": "application/json"}
    
    # server-side validation: require businessNumber
    business_number = (payload.fields or {}).get("businessNumber", "").strip()
    if not business_number:
        raise HTTPException(status_code=400, detail="Missing businessNumber in fields")

    # dynamic_variables에 모든 필드 정보 추가
    dynamic_vars = {
        "NAME": payload.fields.get("name", "default name"),
        "CALLBACK_NUMBER": payload.fields.get("callbackNumber", "default callback number"),
        "SPECIAL_REQUESTS": payload.fields.get("specialRequests", "default notes"),
        "PURPOSE": payload.fields.get("purpose", "default purpose"),
        "QUERY": payload.fields.get("query", "default query"),
        "TIME": payload.fields.get("time", "default time"),
        "PEOPLE": str(payload.fields.get("people", "default people")),
        "BUSINESS_NUMBER": business_number,
    }
    
    data = {
        "agent_id": AGENT_ID,
        "agent_phone_number_id": PHONE_NUMBER_ID,
        "to_number": business_number,
        "conversation_initiation_client_data": {
            "type": "conversation_initiation_client_data",
            "dynamic_variables": dynamic_vars
        }
    }

    # Print payload details for debugging in terminal
    try:
        print("[/call] Incoming fields:", payload.fields)
        print("[/call] Resolved to_number:", data.get("to_number"))
        print("[/call] dynamic_variables:", dynamic_vars)
    except Exception:
        pass
    
    try:
        resp = requests.post(url, headers=headers, json=data, timeout=30)
        
        if not resp.ok:
            raise HTTPException(
                status_code=502,
                detail={"status": resp.status_code, "body": resp.text}
            )
        body = resp.json()
        
        return {
            "ok": True,
            "call_id": body.get("callSid") or body.get("conversation_id"),
            "response": body
        }
    except requests.RequestException as e:
        raise HTTPException(status_code=502, detail=str(e))
