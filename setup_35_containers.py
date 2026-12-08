import sys
from setup_containers import ensure_profile_and_session, PROFILE_DIR

if __name__ == "__main__":
    force_flag = "--force" in sys.argv
    force_login_flag = "--force-login" in sys.argv
    count = None
    for arg in sys.argv[1:]:
        if arg.isdigit():
            count = int(arg)
            break
    ensure_profile_and_session(store_count=count, force=force_flag, force_login=force_login_flag)
