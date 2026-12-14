Requirements:
==============

- vllm only run on ubuntu
- in window need wsl and ubuntu.
- so install ubuntu and wsl

  
Step 1:
=======

```
C:\Users\aruns>wsl -l -v
  NAME              STATE           VERSION
* Ubuntu            Stopped         2
  docker-desktop    Stopped         2

```

Step 2:install uv,python on ubuntu:
===================================


```
sudo apt update
sudo apt install -y build-essential python3-dev curl

# uv is a fast Python installer, it also gives us Python 3.12
curl -LsSf https://astral.sh/uv/install.sh | sh
source ~/.local/bin/env

uv venv --python 3.12 ~/venvs/vllm-demo
source ~/venvs/vllm-demo/bin/activate
uv pip install vllm
```


Step 3: create mount drive on windows:
======================================================


go to windows path in ubuntu (vllm-demo) arun@Home:/mnt/c/WorkSpace/VLLMInference$

without vllm
=============

<img width="3837" height="1060" alt="image" src="https://github.com/user-attachments/assets/c8fd3c61-400f-4e71-a0f8-6a9ecfd5a9bc" />

with VLLM
=============


<img width="3725" height="1307" alt="image" src="https://github.com/user-attachments/assets/64987b3f-db32-4bec-8ed3-757da0311d5e" />
