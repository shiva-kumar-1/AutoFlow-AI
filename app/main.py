
import os
import secrets
import time
import threading
from collections import deque
from functools import wraps
import json
import re
import socket
import ipaddress
from datetime import datetime, timezone
from typing import Literal, Optional
from urllib.parse import urlparse

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from google import genai
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
MONGODB_URI = os.getenv("MONGODB_URI")
DATABASE_NAME = os.getenv("DATABASE_NAME", "autoflow_ai")

DEMO_MODE = os.getenv("DEMO_MODE", "false").lower() == "true"
DEMO_ACCESS_CODE = os.getenv("DEMO_ACCESS_CODE", "")

DEMO_ALLOWED_HOSTS = {
    host.strip().lower()
    for host in os.getenv(
        "DEMO_ALLOWED_HOSTS",
        "example.com,example.org"
    ).split(",")
    if host.strip()
}
DEMO_REQUESTS_PER_MINUTE = int(
    os.getenv("DEMO_REQUESTS_PER_MINUTE", "5")
)
DEMO_REQUESTS_PER_DAY = int(
    os.getenv("DEMO_REQUESTS_PER_DAY", "30")
)

if DEMO_REQUESTS_PER_MINUTE < 1 or DEMO_REQUESTS_PER_DAY < 1:
    raise RuntimeError("Demo request limits must be positive")

demo_task_lock = threading.Lock()
demo_rate_lock = threading.Lock()
demo_minute_requests = deque()
demo_daily_requests = deque()


def limit_demo_execution(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not DEMO_MODE:
            return func(*args, **kwargs)

        if not demo_task_lock.acquire(blocking=False):
            raise HTTPException(
                status_code=429,
                detail="Another automation is running. Please try again shortly.",
                headers={"Retry-After": "15"}
            )

        try:
            with demo_rate_lock:
                now = time.monotonic()

                while (
                    demo_minute_requests
                    and now - demo_minute_requests[0] >= 60
                ):
                    demo_minute_requests.popleft()

                while (
                    demo_daily_requests
                    and now - demo_daily_requests[0] >= 86400
                ):
                    demo_daily_requests.popleft()

                if len(demo_daily_requests) >= DEMO_REQUESTS_PER_DAY:
                    raise HTTPException(
                        status_code=429,
                        detail="Daily demo request limit reached."
                    )

                if len(demo_minute_requests) >= DEMO_REQUESTS_PER_MINUTE:
                    raise HTTPException(
                        status_code=429,
                        detail="Demo rate limit reached. Please try again later.",
                        headers={"Retry-After": "60"}
                    )

                demo_minute_requests.append(now)
                demo_daily_requests.append(now)

            return func(*args, **kwargs)

        finally:
            demo_task_lock.release()

    return wrapper

if DEMO_MODE and not DEMO_ACCESS_CODE:
    raise RuntimeError("DEMO_ACCESS_CODE is required in demo mode")

MAX_ACTIONS = int(os.getenv("MAX_ACTIONS", "8"))
HEADLESS = os.getenv("BROWSER_HEADLESS", "false").lower() == "true"
BROWSER_HOLD_MS = int(os.getenv("BROWSER_HOLD_MS", "15000"))

CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")
    if origin.strip()
]

if not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY is missing in .env")

if not MONGODB_URI:
    raise RuntimeError("MONGODB_URI is missing in .env")

# --------------------------------------------------
# CLIENTS
# --------------------------------------------------

gemini = genai.Client(api_key=GEMINI_API_KEY)

mongo_client = MongoClient(
    MONGODB_URI,
    serverSelectionTimeoutMS=5000
)

database = mongo_client[DATABASE_NAME]
tasks_collection = database["tasks"]
logs_collection = database["execution_logs"]

app = FastAPI(
    title="AutoFlow AI",
    description="AI-powered browser and workflow automation agent",
    version="1.0.0"
)

@app.middleware("http")
async def protect_demo_api(request: Request, call_next):
    if (
        DEMO_MODE
        and request.url.path.startswith("/api/")
        and request.method != "OPTIONS"
    ):
        supplied_code = request.headers.get("X-Demo-Code", "")

        if not secrets.compare_digest(
            supplied_code.encode("utf-8"),
            DEMO_ACCESS_CODE.encode("utf-8")
        ):
            return JSONResponse(
                status_code=401,
                content={"detail": "Valid demo access code required"}
            )

    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# --------------------------------------------------
# DATA MODELS
# --------------------------------------------------

class TaskRequest(BaseModel):
    instruction: str = Field(min_length=5, max_length=1500)


class BrowserAction(BaseModel):
    type: Literal[
        "navigate",
        "get_title",
        "extract_text",
        "extract_links",
        "search",
        "click_text"
    ]

    url: Optional[str] = None
    selector: Optional[str] = None
    query: Optional[str] = None
    text: Optional[str] = None


class ActionPlan(BaseModel):
    goal: str
    actions: list[BrowserAction] = Field(
        min_length=1,
        max_length=MAX_ACTIONS
    )


# --------------------------------------------------
# SECURITY VALIDATION
# --------------------------------------------------

BLOCKED_CLICK_WORDS = {
    "delete", "remove", "purchase", "buy",
    "checkout", "pay", "submit", "send",
    "confirm", "transfer", "unsubscribe",
    "cancel", "logout"
}


def validate_url(url: str) -> str:
    """Allow public HTTP/HTTPS websites only."""

    try:
        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            raise ValueError("Only HTTP and HTTPS URLs are allowed")

        if not parsed.hostname:
            raise ValueError("Invalid website URL")

        if parsed.username or parsed.password:
            raise ValueError("URLs containing credentials are forbidden")

        hostname = parsed.hostname.lower()

        if DEMO_MODE:
            if parsed.scheme != "https":
                raise ValueError(
                    "Demo mode requires HTTPS websites"
                )

            if hostname not in DEMO_ALLOWED_HOSTS:
                raise ValueError(
                    "Website is not approved for cloud demo mode"
                )

            if parsed.port not in (None, 443):
                raise ValueError(
                    "Custom ports are not allowed in demo mode"
                )

        if hostname == "localhost" or hostname.endswith(".local"):
            raise ValueError("Local websites are not allowed")

        try:
            addresses = socket.getaddrinfo(
                hostname, None, type=socket.SOCK_STREAM
            )

            for address in addresses:
                ip = ipaddress.ip_address(address[4][0])

                if not ip.is_global:
                    raise ValueError(
                        "Private or non-public IP addresses are blocked"
                    )

        except socket.gaierror:
            raise ValueError("Website hostname could not be resolved")

        return url

    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Invalid URL: {exc}")


def validate_plan(plan: ActionPlan):
    """Validate AI-generated actions before execution."""

    for action in plan.actions:

        if DEMO_MODE and action.type not in {
            "navigate",
            "get_title",
            "extract_text",
            "extract_links"
        }:
            raise ValueError(
                "Cloud demo supports navigation and extraction only"
            )

        if action.type == "navigate":
            if not action.url:
                raise ValueError("Navigation requires a URL")

            validate_url(action.url)

        elif action.type == "search":
            if not action.query or len(action.query) > 200:
                raise ValueError("Invalid search query")

            if not action.selector:
                action.selector = 'input[type="search"]'

        elif action.type == "click_text":
            if not action.text:
                raise ValueError("Click action requires text")

            normalized = action.text.lower()

            if any(word in normalized for word in BLOCKED_CLICK_WORDS):
                raise ValueError("Potentially destructive click blocked")


# --------------------------------------------------
# GEMINI AI PLANNER
# --------------------------------------------------

def generate_action_plan(instruction: str) -> ActionPlan:

    system_prompt = """
You are AutoFlow AI, an intelligent browser automation planner.

Convert the user's natural-language instruction into a JSON action plan.

Allowed actions:

1. navigate
   Required: url

2. get_title
   No parameters

3. extract_text
   Optional: selector

4. extract_links
   Optional: selector

5. search
   Required: query
   Optional: selector

6. click_text
   Required: text

Rules:
- Return ONLY valid JSON.
- Never generate Python, JavaScript or shell commands.
- Never generate actions outside the allowed list.
- Never perform purchases, payments, account changes,
  deletion, email sending or other destructive actions.
- Never request passwords, authentication tokens or payment data.
- Use public HTTP/HTTPS URLs only.
- Keep the action plan within the supplied action limit.
- Prefer simple, reliable actions.
- Include navigation before extraction when needed.

Expected structure:
{
  "goal": "Short description",
  "actions": [
    {"type": "navigate", "url": "https://example.com"},
    {"type": "get_title"},
    {"type": "extract_text"},
    {"type": "extract_links"}
  ]
}
"""

    response = gemini.models.generate_content(
        model=GEMINI_MODEL,
        contents=[
            system_prompt,
            "User instruction: " + instruction
        ],
        config={
            "temperature": 0.1,
            "response_mime_type": "application/json"
        }
    )

    if not response.text:
        raise ValueError("Gemini returned an empty response")

    raw = response.text.strip()

    # Remove accidental Markdown code fences.
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    parsed = json.loads(raw)
    plan = ActionPlan.model_validate(parsed)

    validate_plan(plan)

    return plan


# --------------------------------------------------
# PLAYWRIGHT BROWSER AUTOMATION
# --------------------------------------------------

def execute_browser_actions(plan: ActionPlan) -> list:

    validate_plan(plan)

    results = []

    with sync_playwright() as playwright:

        browser = playwright.chromium.launch(
            headless=HEADLESS
        )

        context = browser.new_context(
            viewport={"width": 1366, "height": 768},
            service_workers="block" if DEMO_MODE else "allow",
            java_script_enabled=not DEMO_MODE,
            accept_downloads=not DEMO_MODE
        )

        if DEMO_MODE:
            def restrict_network(route):
                try:
                    if route.request.method not in ("GET", "HEAD"):
                        route.abort()
                        return

                    validate_url(route.request.url)

                except Exception:
                    route.abort()
                    return

                if route.request.resource_type != "document":
                    route.abort()
                    return

                response = None

                try:
                    response = route.fetch(
                        max_redirects=0,
                        max_retries=0,
                        timeout=15000
                    )

                    if not 200 <= response.status < 300:
                        route.abort()
                        return

                    content_type = response.headers.get(
                        "content-type", ""
                    ).lower()

                    if "text/html" not in content_type:
                        route.abort()
                        return

                    route.fulfill(
                        status=response.status,
                        content_type="text/html",
                        body=response.body(),
                        headers={
                            "Content-Security-Policy":
                                "default-src 'none'; "
                                "base-uri 'none'; "
                                "form-action 'none'"
                        }
                    )

                except Exception:
                    route.abort()

                finally:
                    if response is not None:
                        response.dispose()

            context.route("**/*", restrict_network)

        page = context.new_page()
        page.set_default_timeout(10000)

        try:

            for index, action in enumerate(plan.actions, start=1):

                result = {
                    "step": index,
                    "action": action.type,
                    "status": "completed",
                    "data": None
                }

                try:

                    if action.type == "navigate":

                        validate_url(action.url)

                        page.goto(
                            action.url,
                            wait_until="domcontentloaded",
                            timeout=20000
                        )

                        # Check the final URL after redirects.
                        validate_url(page.url)

                        result["data"] = {
                            "url": page.url,
                            "title": page.title()
                        }

                    elif action.type == "get_title":

                        result["data"] = page.title()

                    elif action.type == "extract_text":

                        locator = (
                            page.locator(action.selector)
                            if action.selector
                            else page.locator("body")
                        )

                        result["data"] = locator.first.inner_text()[:5000]

                    elif action.type == "extract_links":

                        links = page.locator("a").evaluate_all(
                            """elements => elements.slice(0, 30).map(a => ({
                                text: (a.innerText || a.textContent || '').trim(),
                                url: a.href
                            }))"""
                        )

                        result["data"] = links

                    elif action.type == "search":

                        selector = action.selector or 'input[type="search"]'

                        search_box = page.locator(selector).first
                        search_box.fill(action.query)
                        search_box.press("Enter")
                        page.wait_for_load_state(
                            "domcontentloaded",
                            timeout=10000
                        )

                        validate_url(page.url)

                        result["data"] = {
                            "url": page.url,
                            "title": page.title()
                        }

                    elif action.type == "click_text":

                        locator = page.get_by_text(
                            action.text,
                            exact=True
                        ).first

                        # Only allow same-tab navigation or
                        # non-navigating interactions.
                        previous_url = page.url

                        locator.click(timeout=5000)

                        if page.url != previous_url:
                            validate_url(page.url)

                        result["data"] = {
                            "clicked": action.text,
                            "url": page.url
                        }

                except Exception as exc:

                    result["status"] = "failed"
                    result["error"] = str(exc)

                results.append(result)

                if result["status"] == "failed":
                    break

        finally:
            if BROWSER_HOLD_MS > 0:
                page.wait_for_timeout(BROWSER_HOLD_MS)
            context.close()
            browser.close()
            # playwright.stop()

    return results


# --------------------------------------------------
# DATABASE & LOGGING
# --------------------------------------------------

def save_task(record: dict):

    try:
        tasks_collection.insert_one(record)

        logs_collection.insert_one({
            "task_id": record["task_id"],
            "status": record["status"],
            "created_at": datetime.now(timezone.utc),
            "message": "Task execution record saved"
        })

    except PyMongoError as exc:
        raise RuntimeError(f"MongoDB operation failed: {exc}")


# --------------------------------------------------
# API ENDPOINTS
# --------------------------------------------------

@app.get("/")
def home():

    return {
        "application": "AutoFlow AI",
        "version": "1.0.0",
        "description": "Intelligent Browser & Workflow Automation Agent",
        "status": "running",
        "documentation": "/docs"
    }


@app.get("/health")
def health():

    try:
        mongo_client.admin.command("ping")

        return {
            "status": "healthy",
            "gemini_configured": bool(GEMINI_API_KEY),
            "mongodb": "connected"
        }

    except Exception as exc:

        raise HTTPException(
            status_code=503,
            detail=f"Database health check failed: {exc}"
        )




@app.post("/api/tasks")
@limit_demo_execution
def create_task(request: TaskRequest):

    task_id = datetime.now(timezone.utc).strftime(
        "%Y%m%d%H%M%S%f"
    )
    created_at = datetime.now(timezone.utc)

    try:
        # 1. Gemini interprets the instruction.
        plan = generate_action_plan(request.instruction)

        # 2. Create running task record.
        record = {
            "task_id": task_id,
            "instruction": request.instruction,
            "goal": plan.goal,
            "generated_actions": [
                action.model_dump()
                for action in plan.actions
            ],
            "execution_results": [],
            "status": "running",
            "created_at": created_at,
            "completed_at": None
        }

        tasks_collection.insert_one(record)

        logs_collection.insert_one({
            "task_id": task_id,
            "status": "running",
            "message": "AI plan generated; browser execution started",
            "created_at": datetime.now(timezone.utc)
        })

        # 3. Execute browser automation.
        results = execute_browser_actions(plan)

        failed = any(
            item["status"] == "failed"
            for item in results
        )

        status = "failed" if failed else "completed"

        # 4. Update MongoDB with final execution results.
        tasks_collection.update_one(
            {"task_id": task_id},
            {
                "$set": {
                    "execution_results": results,
                    "status": status,
                    "completed_at": datetime.now(timezone.utc)
                }
            }
        )

        logs_collection.insert_one({
            "task_id": task_id,
            "status": status,
            "message": "Browser automation finished",
            "created_at": datetime.now(timezone.utc)
        })

        return {
            "task_id": task_id,
            "goal": plan.goal,
            "instruction": request.instruction,
            "generated_actions": record["generated_actions"],
            "execution_results": results,
            "status": status
        }

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    except PyMongoError as exc:
        raise HTTPException(status_code=503, detail=str(exc))

    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))



@app.get("/api/tasks")
def get_tasks(limit: int = 10):

    limit = max(1, min(limit, 50))

    try:

        records = list(
            tasks_collection.find(
                {},
                {"_id": 0}
            ).sort(
                "created_at", -1
            ).limit(limit)
        )

        return {
            "count": len(records),
            "tasks": records
        }

    except PyMongoError as exc:

        raise HTTPException(
            status_code=503,
            detail=str(exc)
        )


@app.get("/api/tasks/{task_id}")
def get_task(task_id: str):

    record = tasks_collection.find_one(
        {"task_id": task_id},
        {"_id": 0}
    )

    if not record:
        raise HTTPException(
            status_code=404,
            detail="Task not found"
        )

    return record


@app.get("/api/logs")
def get_logs(limit: int = 20):

    limit = max(1, min(limit, 100))

    records = list(
        logs_collection.find(
            {},
            {"_id": 0}
        ).sort(
            "created_at", -1
        ).limit(limit)
    )

    return {
        "count": len(records),
        "logs": records
    }
