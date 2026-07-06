# 🏛️ Socrates — Multi-Agent Socratic Learning System

> "I cannot teach anybody anything. I can only make them think." — Socrates

A Socratic AI learning companion powered by Google Gemini and Antigravity.
Instead of giving direct answers, Socrates guides you to discover knowledge 
yourself — through questions, analogies, and challenges.

## 🏗️ Architecture

4 Agents working together:
- Orchestrator (Socrates) → coordinates everything
- SearchAgent → real-time web search with Antigravity
- QuizAgent → tests your knowledge
- ProgressAgent → tracks your learning in SQLite database

## ✅ Kaggle Concepts Used
- Multi-Agent System
- Antigravity (Google Search Tool)  
- Security (API key via .env)
- Persistent Memory (SQLite)
- Tool Use

## 🚀 Setup
pip install google-genai google-adk python-dotenv
echo GOOGLE_API_KEY=your_key > .env
python socrates_multi_agent.py

## 💬 Commands
- Ask anything → Socrates guides you with questions
- 'test me' → Quiz Agent starts
- 'progress' → learning dashboard
- 'analyze' → AI analyzes your journey
- 'exit' → saves and quits