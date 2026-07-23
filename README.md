# RepoSense

# inside WSL, in your project folder
cd ~/projects/reposense/backend
python3 -m venv venv
source venv/bin/activate
pip install "mcp[cli]>=1.25  # pin below is more important, see note
pip install httpx python-dotenv