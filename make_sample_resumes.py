"""
Run this once to create the sample resume files:
    python make_sample_resumes.py
"""
import os, sys
sys.path.insert(0, "src")   # so we can run from the project root

OUT = os.path.join(os.path.dirname(__file__), "sample_data")
os.makedirs(OUT, exist_ok=True)


def ananya_pdf():
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    path = os.path.join(OUT, "ananya_sharma.pdf")
    c = canvas.Canvas(path, pagesize=letter)
    _, h = letter

    lines = [
        "Ananya Sharma",
        "Senior Data Analyst",
        "ananya.sharma@gmail.com  |  +91-98765-43210",
        "linkedin.com/in/ananyasharma-ds  |  github.com/ananyasharma",
        "",
        "Skills",
        "Python, SQL, Machine Learning, TensorFlow, Pandas, NumPy, AWS, Tableau",
        "",
        "Experience",
        "DataNova Systems Pvt Ltd",
        "Senior Data Analyst",
        "Jan 2022 - Present",
        "Led churn-prediction modeling for 2M-user subscription platform.",
        "",
        "Brightline Analytics",
        "Data Analyst",
        "Jun 2019 - Dec 2021",
        "Built executive dashboards and automated weekly reporting pipelines.",
        "",
        "Education",
        "IIT Bombay",
        "B.Tech, Computer Science",
        "2019",
    ]
    y = h - 60
    for line in lines:
        c.drawString(60, y, line)
        y -= 15
    c.save()
    print("Created:", path)


def rohit_docx():
    import docx

    path = os.path.join(OUT, "rohit_verma.docx")
    d = docx.Document()
    for line in [
        "Rohit Verma",
        "Machine Learning Engineer",
        "rohit.verma@outlook.com | +1 415 555 0192",
        "linkedin.com/in/rohitverma-ml",
        "",
        "Skills",
        "Python, PyTorch, Deep Learning, NLP, Docker, Kubernetes, Git, FastAPI",
        "",
        "Experience",
        "Quantum Robotics Inc",
        "ML Engineer",
        "Mar 2021 - present",
        "Designed perception models for warehouse robots; cut latency 40%.",
        "",
        "NovaMind AI",
        "Research Intern",
        "Jun 2020 - Feb 2021",
        "Implemented and benchmarked transformer variants for text classification.",
        "",
        "Education",
        "Stanford University",
        "M.S., Computer Science",
        "2021",
    ]:
        d.add_paragraph(line)
    d.save(path)
    print("Created:", path)


def corrupted_pdf():
    """Not a real PDF — tests graceful degradation."""
    path = os.path.join(OUT, "corrupted_resume.pdf")
    with open(path, "wb") as f:
        f.write(b"this is not a pdf %%EOF garbage bytes")
    print("Created:", path)


if __name__ == "__main__":
    ananya_pdf()
    rohit_docx()
    corrupted_pdf()
