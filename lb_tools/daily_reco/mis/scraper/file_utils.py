import os
import shutil
import time


def safe_copy(source_file, destination_folder):
    """shutil.copy with a clearer error when the destination file is
    locked by another process (typically a leftover Excel window that
    still has the same-named workbook open)."""
    try:
        shutil.copy(source_file, destination_folder)
    except PermissionError as e:
        target = os.path.join(destination_folder, os.path.basename(source_file))
        raise PermissionError(
            f"Could not overwrite '{target}' - it looks like it's still open in "
            "another program (e.g. a leftover Excel window from a previous run). "
            "Close it and re-run."
        ) from e


def delete_files_in_folder_no_subdirs(folder_path):
    if not os.path.exists(folder_path):
        print(f"Folder not found: {folder_path}")
        return

    for filename in os.listdir(folder_path):
        file_path = os.path.join(folder_path, filename)
        if os.path.isfile(file_path):
            try:
                os.remove(file_path)
            except OSError as e:
                print(f"Error deleting {file_path}: {e}")


def wait_for_download(download_dir, partial_file_name, timeout=30):
    """Waits for a new file whose name contains `partial_file_name` to
    appear in `download_dir`, ignoring in-progress `.crdownload` files."""
    elapsed_time = 0

    while elapsed_time < timeout:
        list_of_files = os.listdir(download_dir)
        list_of_files = [f for f in list_of_files if not f.endswith(".crdownload")]

        if not list_of_files:
            time.sleep(1)
            elapsed_time += 1
            continue

        list_of_files.sort(key=lambda x: os.path.getmtime(os.path.join(download_dir, x)))
        latest_file = os.path.join(download_dir, list_of_files[-1])
        print(latest_file)

        if partial_file_name in latest_file:
            print(f"Matching file downloaded: {latest_file}")
            return latest_file

        time.sleep(1)
        elapsed_time += 1

    print(f"No file matching '{partial_file_name}' downloaded within the timeout period.")
    return None
