Requirements:
==============

- vllm only support ubuntu not native windows.
- try to set up ubuntu on wsl.

  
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

<img width="3790" height="805" alt="image" src="https://github.com/user-attachments/assets/46dd9e26-9333-4c3a-95b5-c143f1f26595" />


 
