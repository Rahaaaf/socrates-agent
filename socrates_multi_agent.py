# ═══════════════════════════════════════════════════════════════
#   SOCRATES MULTI-AGENT SYSTEM v3
#   
#   Architektur:
#   - OrchestratorAgent  → Socrates selbst (der Chef)
#   - SearchAgent        → Sucht im Web mit Antigravity
#   - QuizAgent          → Testet dein Wissen
#   - ProgressAgent      → Trackt und analysiert Fortschritt
#
#   Warum Multi-Agent?
#   Ein Agent = ein Generalist (macht alles mittelmäßig)
#   Multi-Agent = Spezialisten-Team (jeder ist Experte)
#   
#   Das ist wie: Arzt + Spezialist + Labor zusammen
#   statt ein Arzt der alles alleine macht
# ═══════════════════════════════════════════════════════════════

import os
import sqlite3
import datetime
import json
from dotenv import load_dotenv
from google import genai
from google.genai import types

# ── Setup ─────────────────────────────────────────────────────
load_dotenv()
api_key = os.getenv("GOOGLE_API_KEY")
if not api_key:
    print("❌ GOOGLE_API_KEY fehlt in .env!")
    exit()

client = genai.Client(api_key=api_key)
MODEL  = "gemini-2.5-flash"

# ═══════════════════════════════════════════════════════════════
#   DATENBANK
#   Jetzt mit 3 Tabellen:
#   1. sessions  → jede Lernsession
#   2. progress  → welche Themen du lernst
#   3. quiz_results → wie gut du bei Quiz warst
# ═══════════════════════════════════════════════════════════════

def init_db():
    conn = sqlite3.connect("socrates_memory.db")
    c = conn.cursor()
    
    c.execute("""CREATE TABLE IF NOT EXISTS sessions (
        id       INTEGER PRIMARY KEY AUTOINCREMENT,
        topic    TEXT,
        summary  TEXT,
        date     TEXT,
        duration INTEGER
    )""")
    
    c.execute("""CREATE TABLE IF NOT EXISTS progress (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        topic       TEXT UNIQUE,
        times_asked INTEGER DEFAULT 1,
        last_seen   TEXT,
        understood  INTEGER DEFAULT 0
    )""")
    
    # NEU: Quiz Ergebnisse
    c.execute("""CREATE TABLE IF NOT EXISTS quiz_results (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        topic      TEXT,
        question   TEXT,
        correct    INTEGER,
        date       TEXT
    )""")
    
    conn.commit()
    conn.close()

def save_to_db(table, data):
    """Universelle Funktion zum Speichern in jede Tabelle."""
    conn = sqlite3.connect("socrates_memory.db")
    c = conn.cursor()
    
    if table == "progress":
        c.execute(
            "INSERT OR IGNORE INTO progress (topic, last_seen) VALUES (?, ?)",
            (data["topic"], datetime.datetime.now().strftime("%Y-%m-%d"))
        )
        c.execute(
            """UPDATE progress 
               SET times_asked = times_asked + 1,
                   last_seen   = ?
               WHERE topic = ?""",
            (datetime.datetime.now().strftime("%Y-%m-%d"), data["topic"])
        )
    
    elif table == "quiz_results":
        c.execute(
            "INSERT INTO quiz_results (topic, question, correct, date) VALUES (?, ?, ?, ?)",
            (data["topic"], data["question"],
             data["correct"], datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))
        )
    
    elif table == "sessions":
        c.execute(
            "INSERT INTO sessions (topic, summary, date, duration) VALUES (?, ?, ?, ?)",
            (data["topic"], data["summary"],
             datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), data["duration"])
        )
    
    conn.commit()
    conn.close()

def get_full_progress():
    """Holt kompletten Fortschritt aus der Datenbank."""
    conn = sqlite3.connect("socrates_memory.db")
    c = conn.cursor()
    
    # Themen Fortschritt
    c.execute("SELECT topic, times_asked, last_seen FROM progress ORDER BY times_asked DESC")
    topics = c.fetchall()
    
    # Quiz Statistik
    c.execute("SELECT topic, COUNT(*), SUM(correct) FROM quiz_results GROUP BY topic")
    quiz_stats = c.fetchall()
    
    conn.close()
    return topics, quiz_stats

# ═══════════════════════════════════════════════════════════════
#   AGENT 1: SEARCH AGENT
#   
#   Aufgabe: Sucht aktuelle Informationen im Web
#   Tool: Antigravity (google_search)
#   
#   Warum ein eigener Agent?
#   → Spezialisiert nur aufs Suchen
#   → Gibt strukturierte Ergebnisse zurück
#   → Orchestrator benutzt diese Ergebnisse
# ═══════════════════════════════════════════════════════════════

class SearchAgent:
    def __init__(self):
        self.name = "SearchAgent"
    
    def search(self, query):
        """
        Sucht im Web und gibt eine saubere Zusammenfassung zurück.
        
        Antigravity ist hier das Herzstück:
        types.Tool(google_search=types.GoogleSearch())
        → Das gibt dem Agent Zugang zu Google Search!
        """
        print(f"\n   🔍 [SearchAgent] Suche: '{query}'...")
        
        try:
            response = client.models.generate_content(
                model=MODEL,
                contents=f"""
                Suche nach aktuellen Informationen zu: {query}
                
                Gib eine kurze, faktenbasierte Zusammenfassung.
                Fokus auf: Definitionen, aktuelle Entwicklungen, Beispiele.
                Antworte auf Deutsch in 3-4 Sätzen.
                """,
                config=types.GenerateContentConfig(
                    tools=[
                        # ← ANTIGRAVITY!
                        types.Tool(google_search=types.GoogleSearch())
                    ],
                    temperature=0.3  # Niedrig = präziser, faktenbasierter
                )
            )
            result = response.text or "Keine Ergebnisse gefunden."
            print(f"   ✅ [SearchAgent] Fertig!")
            return result
            
        except Exception as e:
            return f"Suche fehlgeschlagen: {str(e)}"


# ═══════════════════════════════════════════════════════════════
#   AGENT 2: QUIZ AGENT
#   
#   Aufgabe: Testet dein Wissen durch clevere Fragen
#   Warum wichtig?
#   → Aktives Erinnern = 3x besseres Lernen als nur Lesen
#   → Gibt dir Feedback wie gut du ein Thema verstanden hast
#   → Speichert Ergebnisse in Datenbank
# ═══════════════════════════════════════════════════════════════

class QuizAgent:
    def __init__(self):
        self.name = "QuizAgent"
        self.current_topic = None
        self.current_question = None
    
    def generate_quiz(self, topic, difficulty="mittel"):
        """
        Erstellt eine Sokrat ische Quiz-Frage zu einem Thema.
        
        Warum keine Multiple-Choice?
        → Offene Fragen = tieferes Denken
        → Sokrat ische Methode auch beim Quiz!
        """
        self.current_topic = topic
        
        prompt = f"""
        Erstelle eine einzige Lernfrage zum Thema: {topic}
        Schwierigkeit: {difficulty}
        
        Regeln:
        - Offene Frage (kein Multiple Choice)
        - Praktisch und alltagsnah
        - Testet echtes Verständnis, nicht Auswendiglernen
        - Auf Deutsch
        - Format: Nur die Frage, nichts anderes
        """
        
        response = client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.8)
        )
        
        self.current_question = response.text.strip()
        return self.current_question
    
    def evaluate_answer(self, user_answer):
        """
        Bewertet die Antwort und gibt sokrat isches Feedback.
        Speichert das Ergebnis in der Datenbank.
        """
        prompt = f"""
        Thema: {self.current_topic}
        Frage: {self.current_question}
        Antwort des Lernenden: {user_answer}
        
        Bewerte die Antwort als Socrates:
        1. Ist die Antwort korrekt? (ja/teilweise/nein)
        2. Lobe was richtig war
        3. Stelle eine Folgefrage für was falsch/unklar war
        4. Gib einen Score: 1 (falsch) oder 0 (richtig) — 
           nur diese Zahl am Ende in eckigen Klammern [0] oder [1]
        
        Antworte auf Deutsch, max 4 Sätze + Score.
        """
        
        response = client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.5)
        )
        
        feedback = response.text.strip()
        
        # Score aus Antwort extrahieren
        correct = 1
        if "[0]" in feedback:
            correct = 0
            feedback = feedback.replace("[0]", "").strip()
        elif "[1]" in feedback:
            correct = 1
            feedback = feedback.replace("[1]", "").strip()
        
        # In Datenbank speichern
        save_to_db("quiz_results", {
            "topic": self.current_topic,
            "question": self.current_question,
            "correct": correct
        })
        
        return feedback, correct


# ═══════════════════════════════════════════════════════════════
#   AGENT 3: PROGRESS AGENT
#   
#   Aufgabe: Analysiert deinen Lernfortschritt
#   und gibt personalisierte Empfehlungen
#   
#   Warum wichtig?
#   → Zeigt dir was du schon gut kannst
#   → Zeigt was du nochmal üben solltest
#   → Motiviert durch Visualisierung des Fortschritts
# ═══════════════════════════════════════════════════════════════

class ProgressAgent:
    def __init__(self):
        self.name = "ProgressAgent"
    
    def analyze(self):
        """
        Holt Daten aus der Datenbank und
        lässt Gemini eine intelligente Analyse machen.
        """
        topics, quiz_stats = get_full_progress()
        
        if not topics:
            return "Du hast noch nichts gelernt. Fang an zu fragen!"
        
        # Daten für Gemini aufbereiten
        topics_text = "\n".join(
            [f"- {t}: {c}x gefragt, zuletzt {l}" for t, c, l in topics]
        )
        
        quiz_text = "Noch keine Quiz gemacht."
        if quiz_stats:
            quiz_text = "\n".join(
                [f"- {t}: {int(s or 0)}/{int(total)} richtig" 
                 for t, total, s in quiz_stats]
            )
        
        # Gemini analysiert den Fortschritt
        prompt = f"""
        Analysiere den Lernfortschritt dieses Lernenden:
        
        Gelernte Themen:
        {topics_text}
        
        Quiz Ergebnisse:
        {quiz_text}
        
        Als Socrates:
        1. Lobe den Fortschritt
        2. Erkenne Stärken
        3. Empfehle was als nächstes gelernt werden sollte
        4. Stelle eine motivierende Frage
        
        Antworte auf Deutsch, max 6 Sätze.
        """
        
        response = client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.6)
        )
        
        return response.text.strip()
    
    def show_dashboard(self):
        """Zeigt ein schönes Text-Dashboard."""
        topics, quiz_stats = get_full_progress()
        
        print("\n" + "═" * 55)
        print("   📊 DEIN LERNFORTSCHRITT")
        print("═" * 55)
        
        if not topics:
            print("   Noch nichts gelernt — fang an!")
        else:
            print("   📚 Gelernte Themen:")
            for topic, times, last_seen in topics:
                bar = "█" * min(times, 10)
                print(f"   {topic:<15} {bar:<10} {times}x  |  {last_seen}")
        
        print()
        
        if quiz_stats:
            print("   🎯 Quiz Ergebnisse:")
            for topic, total, correct in quiz_stats:
                score = int(correct or 0)
                total = int(total)
                pct   = int((score / total) * 100) if total > 0 else 0
                print(f"   {topic:<15} {score}/{total} richtig ({pct}%)")
        
        print("═" * 55 + "\n")


# ═══════════════════════════════════════════════════════════════
#   ORCHESTRATOR: SOCRATES (Der Chef-Agent)
#   
#   Aufgabe: Koordiniert alle anderen Agenten
#   Entscheidet: Wann Search? Wann Quiz? Wann Progress?
#   
#   Das ist das Herz des Multi-Agent Systems!
#   Der Orchestrator = das Gehirn das entscheidet
#   welcher Spezialist gebraucht wird
# ═══════════════════════════════════════════════════════════════

class SocratesOrchestrator:
    def __init__(self):
        # Alle Agenten initialisieren
        self.search_agent    = SearchAgent()
        self.quiz_agent      = QuizAgent()
        self.progress_agent  = ProgressAgent()
        
        self.chat_history    = []
        self.current_topic   = "Allgemein"
        self.session_start   = datetime.datetime.now()
        self.quiz_mode       = False
        
        print("✅ Alle Agenten bereit!")
    
    def detect_intent(self, user_message):
        """
        Erkennt was der Nutzer will.
        
        Das ist Intent Detection — ein wichtiges KI-Konzept!
        Statt if/else benutzen wir Gemini selbst um zu entscheiden.
        
        Mögliche Intents:
        - LEARN   → normales Lernen/Fragen
        - SEARCH  → braucht aktuelle Web-Info
        - QUIZ    → will getestet werden
        - ANSWER  → beantwortet Quiz-Frage
        - EXIT    → beenden
        """
        if self.quiz_mode:
            return "ANSWER"
        
        prompt = f"""
        Analysiere diese Nachricht: "{user_message}"
        
        Welche Absicht hat der Nutzer?
        Antworte NUR mit einem dieser Wörter:
        LEARN / SEARCH / QUIZ / EXIT
        
        SEARCH wenn: aktuelle News, neueste Version, 2025/2026, 
                     "was gibt es neues", spezifische Fakten
        QUIZ wenn: "teste mich", "quiz", "frage mich", "überprüfe"
        EXIT wenn: "exit", "tschüss", "bye", "beenden"
        LEARN für alles andere
        
        Nur ein Wort als Antwort!
        """
        
        response = client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.1)
        )
        
        intent = response.text.strip().upper()
        if intent not in ["LEARN", "SEARCH", "QUIZ", "ANSWER", "EXIT"]:
            intent = "LEARN"
        
        return intent
    
    def detect_topic(self, user_message):
        """Erkennt das Thema der Frage."""
        topics_map = {
            "ip": "Netzwerk", "tcp": "Netzwerk", "udp": "Netzwerk",
            "dns": "Netzwerk", "http": "Web", "html": "Web",
            "css": "Web", "javascript": "Web", "api": "Web",
            "ki": "KI", "ai": "KI", "neural": "KI",
            "machine learning": "KI", "deep learning": "KI",
            "sql": "Datenbank", "datenbank": "Datenbank",
            "netzwerk": "Netzwerk", "web": "Web"
        }
        msg_lower = user_message.lower()
        for keyword, topic in topics_map.items():
            if keyword in msg_lower:
                save_to_db("progress", {"topic": topic})
                return topic
        return self.current_topic
    
    def respond(self, user_message):
        """
        Haupt-Entscheidungslogik des Orchestrators.
        
        Ablauf:
        1. Intent erkennen (was will der Nutzer?)
        2. Thema erkennen (worüber geht es?)
        3. Richtigen Agent aufrufen
        4. Antwort als Socrates formulieren
        """
        # 1. Intent + Thema erkennen
        intent = self.detect_intent(user_message)
        self.current_topic = self.detect_topic(user_message)
        
        print(f"\n   [System] Intent: {intent} | Thema: {self.current_topic}")
        
        # 2. Richtigen Agent aufrufen
        extra_context = ""
        
        if intent == "EXIT":
            return "__EXIT__"
        
        elif intent == "SEARCH":
            # Search Agent sucht im Web
            search_result = self.search_agent.search(user_message)
            extra_context = f"\n[Web-Suche ergab]: {search_result}\n"
        
        elif intent == "QUIZ":
            # Quiz Agent erstellt eine Frage
            question = self.quiz_agent.generate_quiz(self.current_topic)
            self.quiz_mode = True
            return f"🎯 **Quiz Zeit!**\n\n{question}\n\n*(Antworte einfach und ich bewerte dich!)*"
        
        elif intent == "ANSWER":
            # Quiz Agent bewertet die Antwort
            feedback, correct = self.quiz_agent.evaluate_answer(user_message)
            self.quiz_mode = False
            emoji = "✅" if correct else "💭"
            return f"{emoji} {feedback}"
        
        # 3. Socrates antwortet (LEARN oder nach SEARCH)
        self.chat_history.append(
            types.Content(
                role="user",
                parts=[types.Part(text=extra_context + user_message)]
            )
        )
        
        socrates_prompt = f"""
        Du bist Socrates, ein weiser KI-Lernbegleiter.
        Aktuelles Thema: {self.current_topic}
        
        Sokrat ische Methode:
        - Stelle Fragen statt direkte Antworten zu geben
        - Benutze einfache Analogien
        - Lobe Denkfortschritte
        - Eine Folgefrage am Ende
        
        Antworte auf Deutsch, max 4 Sätze + 1 Frage.
        """
        
        response = client.models.generate_content(
            model=MODEL,
            contents=self.chat_history,
            config=types.GenerateContentConfig(
                system_instruction=socrates_prompt,
                temperature=0.7,
                tools=[types.Tool(google_search=types.GoogleSearch())]
            )
        )
        
        answer = response.text or "Lass mich nachdenken..."
        
        self.chat_history.append(
            types.Content(
                role="model",
                parts=[types.Part(text=answer)]
            )
        )
        
        return answer


# ═══════════════════════════════════════════════════════════════
#   HAUPTPROGRAMM
# ═══════════════════════════════════════════════════════════════

def main():
    init_db()
    
    print("\n" + "═" * 60)
    print("   🏛️  SOCRATES MULTI-AGENT SYSTEM v3")
    print("═" * 60)
    print("   Befehle:")
    print("   'fortschritt'  → Dashboard anzeigen")
    print("   'analysiere'   → KI analysiert deinen Fortschritt")
    print("   'teste mich'   → Quiz starten")
    print("   'exit'         → Beenden")
    print("═" * 60 + "\n")
    
    # Orchestrator starten
    socrates = SocratesOrchestrator()
    session_start = datetime.datetime.now()
    
    # Begrüßung
    print("\n[Socrates] Sei gegrüßt! Ich bin Socrates mit meinem")
    print("[Socrates] Team aus spezialisierten Agenten.")
    print("[Socrates] Womit möchtest du heute beginnen?\n")
    
    # Haupt-Loop
    while True:
        user_input = input("[Du] ").strip()
        
        if not user_input:
            continue
        
        # Spezial-Befehle
        if user_input.lower() == "fortschritt":
            socrates.progress_agent.show_dashboard()
            continue
        
        if user_input.lower() == "analysiere":
            print("\n[ProgressAgent] Analysiere deine Lernreise...\n")
            analysis = socrates.progress_agent.analyze()
            print(f"[Socrates] {analysis}\n")
            continue
        
        # Socrates antworten lassen
        response = socrates.respond(user_input)
        
        if response == "__EXIT__":
            duration = (datetime.datetime.now() - session_start).seconds // 60
            save_to_db("sessions", {
                "topic": socrates.current_topic,
                "summary": "Lernsession beendet",
                "duration": duration
            })
            print(f"\n[Socrates] Ausgezeichnet! {duration} Minuten gelernt heute.")
            print("[Socrates] Der Weg zur Weisheit beginnt mit der ersten Frage. 🏛️\n")
            break
        
        print(f"\n[Socrates] {response}\n")


if __name__ == "__main__":
    main()