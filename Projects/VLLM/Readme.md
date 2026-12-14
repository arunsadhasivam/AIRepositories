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

without VLLM
=============

<img width="3757" height="725" alt="image" src="https://github.com/user-attachments/assets/b9a16bae-5a53-4509-93d4-3ba4163ac928" />


with VLLM
=========

below error "Not enough SMs to use max_autotune_gemm mode"
<img width="3667" height="1735" alt="image" src="https://github.com/user-attachments/assets/f68ba3c1-0f8b-4d2c-bcd8-010852a5c6c9" />

