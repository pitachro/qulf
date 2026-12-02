"use client";

import { useState } from "react";
import {
  CodeBlock,
  CodeBlockActions,
  CodeBlockContent,
  CodeBlockCopyButton,
  CodeBlockHeader,
  CodeBlockLine,
  CodeBlockTitle,
} from "@/components/ui/code-block";
import { useHighlightedCode } from "@/hooks/use-highlighted-code";

// ─── Tab definitions ──────────────────────────────────────────────────────────

type Tab = {
  id: string;
  label: string;
  filename: string;
  code: string;
};

const TABS: Tab[] = [
  {
    id: "minimal",
    label: "Minimal Setup",
    filename: "app/auth.py",
    code: `from sqlalchemy.ext.asyncio import (create_async_engine, 
      async_sessionmaker)
from qulf.adapters.sqlalchemy import SQLAlchemyAdapter
from qulf.core import Qulf, QulfConfig

engine = create_async_engine("sqlite+aiosqlite:///./app.db")
session_maker = async_sessionmaker(engine, expire_on_commit=False)

auth = Qulf(
    db=SQLAlchemyAdapter(session_maker),
    config=QulfConfig(secret_key="your-32-char-secret-key-here!!!")
)
# That's it — sign-up, sign-in, sign-out + sessions ready.`,
  },
  {
    id: "orm",
    label: "ORM Integration",
    filename: "app/auth.py",
    code: `from qulf.core import Qulf, QulfConfig

# SQLAlchemy
from qulf.adapters.sqlalchemy import SQLAlchemyAdapter
auth = Qulf(db=SQLAlchemyAdapter(session_maker), config=cfg)

# SQLModel
from qulf.adapters.sqlmodel import SQLModelAdapter
auth = Qulf(db=SQLModelAdapter(session_maker), config=cfg)

# Motor (MongoDB)
from qulf.adapters.motor import MotorAdapter
auth = Qulf(
  db=MotorAdapter(motor_client, db_name="myapp"), 
  config=cfg
)

# Django ORM — no session factory needed
from qulf.adapters.django import DjangoORMAdapter
auth = Qulf(
  db=DjangoORMAdapter(), 
  config=cfg
)`,
  },
  {
    id: "framework",
    label: "Framework Integration",
    filename: "app/main.py",
    code: `from fastapi import FastAPI
from qulf.frameworks.fastapi import serve_qulf
from app.auth import auth

app = FastAPI()

# Mount all auth routes — /sign-up, /sign-in, /sign-out,
# /session, /password-reset … and any plugin routes.
app.include_router(serve_qulf(auth), prefix="/api/auth")


# ── Protecting your own routes ─────────────────────────────
from fastapi import Depends, HTTPException, Request

async def get_current_user(request: Request):
    result = await auth.get_session_from_cookies(request.cookies)
    if not result:
        raise HTTPException(status_code=401, detail="Not authenticated")
    session, user = result
    return user

@app.get("/me")
async def me(user=Depends(get_current_user)):
    return {"email": user.email}`,
  },
  {
    id: "plugins",
    label: "Plugin Usage",
    filename: "app/auth.py",
    code: `from qulf.core import Qulf, QulfConfig
from qulf.plugins.oauth import OAuthPlugin
from qulf.plugins.totp import TOTPPlugin
from qulf.plugins.magic_link import MagicLinkPlugin
from qulf.providers.github import GitHubProvider
from qulf.providers.google import GoogleProvider

async def send_magic_link(email: str, token: str): ...

auth = Qulf(
    db=db_adapter,
    config=QulfConfig(
        secret_key="your-32-char-secret-key-here!!!",
        oauth_providers=[
            GitHubProvider(...),
            GoogleProvider(...),
        ],
    ),
    plugins=[
        OAuthPlugin(),                    # /oauth/{provider}/login + /callback
        TOTPPlugin(),                     # /totp/setup + /totp/verify
        MagicLinkPlugin(send_magic_link), # /magic-link/send + /magic-link/verify
    ],
)`,
  },
  {
    id: "protect",
    label: "Route Protection",
    filename: "app/main.py",
    code: `from litestar import Litestar, Request, Router, get
from litestar.di import Provide
from litestar.exceptions import NotAuthorizedException
from qulf.frameworks.litestar import serve_qulf
from app.auth import auth

async def current_user(request: Request):
    result = await auth.get_session_from_cookies(request.cookies)
    if not result:
        raise NotAuthorizedException()
    session, user = result
    return user

@get("/me", dependencies={"user": Provide(current_user)})
async def me(user) -> dict:
    return {"email": user.email}

app = Litestar(
    route_handlers=[
        Router(path="/api/auth", route_handlers=[serve_qulf(auth)]),
        me,
    ]
)`,
  },
];

export function HeroCodeTabs() {
  const [active, setActive] = useState(TABS[0].id);
  const tab = TABS.find((t) => t.id === active) ?? TABS[0];
  const lines = useHighlightedCode(tab.code, "python");

  return (
    <div className="flex flex-col gap-0 h-125">
      {/* Tab bar */}
      <div
        className="flex overflow-x-auto border-b border-neutral-800 scrollbar-none"
        role="tablist"
        aria-label="Code examples"
      >
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            aria-selected={t.id === active}
            onClick={() => setActive(t.id)}
            className={[
              "shrink-0 px-4 py-3 text-xs font-medium transition-colors whitespace-nowrap border-b-2 -mb-px",
              t.id === active
                ? "border-red-500 text-white"
                : "border-transparent text-neutral-500 hover:text-neutral-300",
            ].join(" ")}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Code block */}
      <div className="flex-1 min-h-0">
        <CodeBlock className="h-full rounded-none border-0 border-neutral-800 bg-black/60 text-xs">
          <CodeBlockHeader className="border-b border-neutral-800 bg-neutral-900/40 px-4 py-2.5">
            <CodeBlockTitle className="text-neutral-400 font-mono text-[11px]">
              {tab.filename}
            </CodeBlockTitle>
            <CodeBlockActions>
              <CodeBlockCopyButton value={tab.code} />
            </CodeBlockActions>
          </CodeBlockHeader>
          <CodeBlockContent
            wrap
            className="h-125 text-neutral-300 py-4 text-[12.5px] leading-[1.7]"
          >
            {lines.map((line, index) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: <static array>
              <CodeBlockLine key={index}>{line}</CodeBlockLine>
            ))}
          </CodeBlockContent>
        </CodeBlock>
      </div>
    </div>
  );
}
