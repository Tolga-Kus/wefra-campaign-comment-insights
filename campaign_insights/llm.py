"""Validated LLM output plus a conservative, bilingual safety backstop."""
from __future__ import annotations
import json
import re
import urllib.parse
from pathlib import Path
from .http import request_json
from .ingest import digest

ROOT = Path(__file__).resolve().parents[1]
TOPICS = {"effect","side_effect","price_availability","usage_question","other","spam"}
SENTIMENTS = {"positive","neutral","negative"}
SAFETY_VERSION = "2026-11-30-v3"
RESPONSE_SCHEMA = {"type":"object","properties":{"topic":{"type":"string","enum":sorted(TOPICS)},"sentiment":{"type":"string","enum":sorted(SENTIMENTS)},"side_effect_flag":{"type":"boolean"},"reason":{"type":"string","minLength":1,"maxLength":160}},"required":["topic","sentiment","side_effect_flag","reason"],"additionalProperties":False}
SAFETY = re.compile(r"nebenwirk|side[ -]?effects?|adverse|ausschlag|rash|allerg|übel|uebel|nause|erbrech|vomit|schwind|dizz|herzras|palpita|kopfschmerz|headache|atemnot|shortness of breath|juck|itch|brenn|burn|schwell|swell|ohnmä|ohnmae|faint|krampf|seizure|blut|bleed|durchfall|diarrh|verstopf|constipat|benommen|drows|müde|muede|taub|numb|zittern|tremor|verschlimm|worse|schlimmer|schwanger|pregnan|überdos|ueberdos|overdos|vergift|poison|schmerz|\bpain\b|\bsick\b|\bweird\b|komisch|druck auf|chest|bauchweh|\bshak|hard to swallow|difficulty swallowing", re.I)

class ModelError(ValueError):
    pass

class InputLimitError(ModelError):
    """A single comment exceeds the supported input size."""

def validate_base_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme not in ("http","https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ModelError("Model base URL must be http(s), without credentials, query or fragment")
    if parsed.scheme=="http" and parsed.hostname not in ("localhost","127.0.0.1","::1"):
        raise ModelError("Remote model endpoints must use HTTPS")
    return value.rstrip("/")

def validate_result(value) -> dict:
    if not isinstance(value,dict) or set(value)!={"topic","sentiment","side_effect_flag","reason"}:
        raise ModelError("Model output must contain exactly topic, sentiment, side_effect_flag, reason")
    if not isinstance(value["topic"],str) or not isinstance(value["sentiment"],str) or value["topic"] not in TOPICS or value["sentiment"] not in SENTIMENTS:
        raise ModelError("Model returned an unknown classification label")
    if type(value["side_effect_flag"]) is not bool:
        raise ModelError("side_effect_flag must be a JSON boolean, not a string or integer")
    if not isinstance(value["reason"],str) or not value["reason"].strip() or len(value["reason"])>1000:
        raise ModelError("Model reason must be a non-empty string of at most 1000 characters")
    result = dict(value)
    result["reason"] = result["reason"].strip()
    if result["side_effect_flag"] or result["topic"]=="side_effect":
        result["side_effect_flag"],result["topic"] = True,"side_effect"
    return result

def safety_backstop(result: dict, text: str) -> dict:
    result = dict(result)
    match = SAFETY.search(text)
    if (match or not text.strip()) and not result["side_effect_flag"]:
        result["side_effect_flag"],result["topic"] = True,"side_effect"
        result["reason"] = ("Conservative safety override: "+(f"possible symptom/concern '{match.group()}'" if match else "missing comment text")+"; human review required. LLM: "+result["reason"])[:1000]
    return result

class Classifier:
    def __init__(self, provider="ollama", model="qwen2.5:3b", base_url=None, api_key=None, timeout=90):
        if provider not in {"ollama","openai","demo"}:
            raise ModelError("Unknown LLM provider")
        if not model or not model.strip():
            raise ModelError("Set LLM_MODEL explicitly")
        self.provider,self.model,self.api_key,self.timeout = provider,model,api_key,timeout
        self.base_url = validate_base_url(base_url or ("http://127.0.0.1:11434" if provider=="ollama" else "https://api.openai.com/v1"))
        self.prompt = (ROOT/"prompts/classify.txt").read_text(encoding="utf-8")
        self.config_hash = digest({"provider":provider,"model":model,"url":self.base_url,"prompt":self.prompt,"safety":SAFETY_VERSION})
        if provider=="openai" and not api_key:
            raise ModelError("Set LLM_API_KEY (or OPENAI_API_KEY) for the API provider; never put keys in Git")

    def input_data(self, row: dict) -> dict:
        # Campaign renames and ingestion timestamps do not change semantic model input.
        return {"comment":row["text"],"language":row.get("language",""),
                "product":row.get("product_name") or "Unknown (unresolved source relation)",
                "active_ingredient":row.get("active_ingredient") or "Unknown"}

    def input_hash(self,row: dict) -> str:
        return digest(self.input_data(row))

    def classify(self,row: dict) -> dict:
        self.last_usage = None
        text = row["text"]
        if self.provider=="demo":
            # Explicit test/demo mode. This is NOT an LLM and never presented as one.
            low=text.casefold()
            topic = ("side_effect" if SAFETY.search(text) or not text.strip() else
                     "price_availability" if any(x in low for x in ("preis","teuer","price","stock","lieferbar")) else
                     "usage_question" if "?" in text else
                     "effect" if any(x in low for x in ("hilft","wirkt","helps","works","besser")) else
                     "spam" if "http" in low else "other")
            sentiment = "negative" if any(x in low for x in ("schlecht","teuer","worse","nicht","rash","übel")) else "positive" if any(x in low for x in ("gut","hilft","helps","works","besser")) else "neutral"
            return {"topic":topic,"sentiment":sentiment,"side_effect_flag":topic=="side_effect",
                    "reason":"DEMO: deterministic test rule; not an LLM analysis."}
        user_json=json.dumps(self.input_data(row),ensure_ascii=False)
        if len(user_json.encode("utf-8"))>3000:
            raise InputLimitError("Comment/context exceeds the supported input size; human review required. Input was not silently truncated.")
        messages = [{"role":"system","content":self.prompt},{"role":"user","content":user_json}]
        if self.provider=="ollama":
            body=request_json(self.base_url+"/api/chat",{"model":self.model,"messages":messages,"stream":False,
                              "format":RESPONSE_SCHEMA,"options":{"temperature":0,"num_ctx":4096,"num_predict":350}},timeout=self.timeout)
            message=body.get("message") if isinstance(body,dict) else None
            raw=message.get("content") if isinstance(message,dict) else None
        else:
            body=request_json(self.base_url+"/chat/completions",{"model":self.model,"messages":messages,"temperature":0,
                              "response_format":{"type":"json_object"}},headers={"Authorization":"Bearer "+self.api_key},timeout=self.timeout)
            try:
                raw=body["choices"][0]["message"]["content"]
            except (KeyError,IndexError,TypeError):
                raw=None
        if isinstance(body,dict):
            usage=body.get("usage")
            if self.provider=="ollama":
                counts={"input_tokens":body.get("prompt_eval_count"),
                        "output_tokens":body.get("eval_count")}
            else:
                usage=usage if isinstance(usage,dict) else {}
                counts={"input_tokens":usage.get("prompt_tokens"),
                        "output_tokens":usage.get("completion_tokens")}
            self.last_usage={key:value for key,value in counts.items()
                             if type(value) is int and value>=0} or None
        if not isinstance(raw,str):
            raise ModelError("Model response has no text content")
        try:
            decoded=json.loads(raw)
        except ValueError as exc:
            raise ModelError("Model did not return a JSON object") from exc
        return safety_backstop(validate_result(decoded),text)
