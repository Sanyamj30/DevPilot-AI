import subprocess
import sys
import os
import time

def main():
    root_dir = os.path.dirname(os.path.abspath(__file__))
    backend_dir = os.path.join(root_dir, "backend")
    frontend_dir = os.path.join(root_dir, "frontend")

    print("================================================================")
    print("  🚀 Starting DevPilot AI Full-Stack Platform")
    print("================================================================")
    print(f"Backend Directory:  {backend_dir}")
    print(f"Frontend Directory: {frontend_dir}")
    print("----------------------------------------------------------------")

    # Ensure project root is in PYTHONPATH so backend packages resolve
    backend_env = os.environ.copy()
    existing_pp = backend_env.get("PYTHONPATH", "")
    backend_env["PYTHONPATH"] = f"{root_dir}{os.pathsep}{existing_pp}" if existing_pp else root_dir
    backend_env["DEVPILOT_TRUSTED_LOCAL_DEV"] = "1"

    # Start Backend
    print("[1/2] Launching Flask Backend API on http://127.0.0.1:5000 ...")
    backend_proc = subprocess.Popen(
        [sys.executable, "app.py"],
        cwd=backend_dir,
        env=backend_env
    )

    time.sleep(2)

    # Start Frontend
    print("[2/2] Launching React+Vite Frontend on http://localhost:5173 ...")
    frontend_proc = subprocess.Popen(
        ["npm", "run", "dev"],
        cwd=frontend_dir,
        shell=True
    )

    print("\n✅ DevPilot AI is running!")
    print("👉 Frontend: http://localhost:5173")
    print("👉 Backend:  http://127.0.0.1:5000/api/health")
    print("\nPress Ctrl+C to stop both servers.\n")

    try:
        backend_proc.wait()
        frontend_proc.wait()
    except KeyboardInterrupt:
        print("\nStopping DevPilot AI servers...")
        backend_proc.terminate()
        frontend_proc.terminate()
        print("Done.")

if __name__ == "__main__":
    main()
