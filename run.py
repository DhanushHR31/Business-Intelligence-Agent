import subprocess
import sys
import time
import os
from dotenv import load_dotenv

load_dotenv()

def run_services():
    print("====================================================")
    print("           Starting Monday BI Agent Suite           ")
    print("====================================================")
    
    # Paths to virtualenv binaries
    python_bin = os.path.join(".venv", "Scripts", "python.exe") if os.name == "nt" else os.path.join(".venv", "bin", "python")
    streamlit_bin = os.path.join(".venv", "Scripts", "streamlit.exe") if os.name == "nt" else os.path.join(".venv", "bin", "streamlit")
    
    # Double check if virtual environment exists
    if not os.path.exists(python_bin):
        print(f"Error: Virtual environment python not found at {python_bin}")
        print("Please run virtual environment setup first.")
        sys.exit(1)
        
    processes = []
    try:
        # 1. Start FastAPI Backend
        print("1. Launching FastAPI Backend on http://localhost:8000...")
        backend_process = subprocess.Popen(
            [python_bin, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "8000"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )
        processes.append(("FastAPI Backend", backend_process))
        
        # Give backend a moment to boot
        time.sleep(2)
        
        # Check if backend started successfully
        if backend_process.poll() is not None:
            print("Error: FastAPI backend failed to start. Logs:")
            out, _ = backend_process.communicate()
            print(out)
            sys.exit(1)
            
        # 2. Start Streamlit Frontend
        print("2. Launching Streamlit Frontend on http://localhost:8501...")
        streamlit_process = subprocess.Popen(
            [streamlit_bin, "run", "main.py", "--server.port", "8501", "--server.address", "127.0.0.1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )
        processes.append(("Streamlit Frontend", streamlit_process))
        
        print("\n====================================================")
        print("Monday BI Agent is active and running!")
        print("  - Backend API: http://localhost:8000")
        print("  - Streamlit UI: http://localhost:8501")
        print("====================================================")
        print("Press Ctrl+C to terminate both processes.\n")
        
        # Log outputs continuously
        while True:
            for name, proc in processes:
                # Non-blocking check for output
                if proc.stdout:
                    line = proc.stdout.readline()
                    if line:
                        print(f"[{name}] {line.strip()}")
            time.sleep(0.1)
            
    except KeyboardInterrupt:
        print("\nStopping Monday BI Agent suite...")
    finally:
        for name, proc in processes:
            print(f"Terminating {name}...")
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                print(f"Killing {name}...")
                proc.kill()
        print("Cleanup completed.")

if __name__ == "__main__":
    run_services()
