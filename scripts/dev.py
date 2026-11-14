"""Start both loopback servers and terminate their process trees on Ctrl+C."""
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def main():
    node=shutil.which('node')
    if not node or not (ROOT/'apps/web/node_modules/next/dist/bin/next').exists():
        sys.exit('Dependencies missing. Follow README.md setup before starting.')
    for port in [3000,8765]:
        try:
            with socket.socket() as sock: sock.bind(('127.0.0.1',port))
        except OSError:
            sys.exit(f'Port {port} is unavailable. Close an earlier Studio instance or the application using that port.')
    processes=[]
    try:
        commands=[([sys.executable,'-m','uvicorn','studio.main:app','--app-dir',str(ROOT/'apps/api'),'--host','127.0.0.1','--port','8765'],ROOT),([node,str(ROOT/'apps/web/node_modules/next/dist/bin/next'),'dev','--hostname','127.0.0.1','--port','3000'],ROOT/'apps/web')]
        for args,cwd in commands:processes.append(subprocess.Popen(args,cwd=cwd))
        print('\nEvans AI Video Studio: http://127.0.0.1:3000\nKeep this terminal open. Press Ctrl+C to stop both servers.\n',flush=True)
        while all(p.poll() is None for p in processes):time.sleep(.5)
    except KeyboardInterrupt:pass
    finally:
        for process in processes:
            if process.poll() is None:
                if os.name=='nt':subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                else:process.terminate()
        for process in processes:
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:process.kill()

if __name__=='__main__':main()
