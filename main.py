import os
import json
import csv
import tempfile
import threading
import http.server
import socketserver
import webbrowser
import sys
import tkinter as tk
from tkinter import filedialog
import re
from dotenv import load_dotenv
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.backends import default_backend

load_dotenv()

try:
    import cv2
    OPENCV_AVAILABLE = True
except ImportError:
    OPENCV_AVAILABLE = False
    print("WARNING: 'opencv-python' is not installed. Video playability will fall back to file-size checks.")

# Content Mapping Configurations
CATEGORY_MAP = {
    "video_lessons": "Videos",
    "video_lesson": "Videos",
    "activity_videos": "Activity Videos",
    "books_ncert": "Syllabus Books",
    "books": "Books",
    "simulation": "Simulation",
    "simulations": "Simulation"
}

DIR_MAP = {
    "video_lessons": "multimediaE",
    "video_lesson": "multimediaE",
    "activity_videos": "videos",
    "books_ncert": "books",
    "books": "books",
    "simulation": "simulation",
    "simulations": "simulation"
}

class ContentVerificationTool:
    def __init__(self, offline_folder, script_dir):
        self.script_dir = script_dir  # Save reports strictly here
        
        if os.path.basename(offline_folder).startswith("offlinetab"):
            self.extract_path = offline_folder
            self.base_dir = os.path.dirname(offline_folder)
        else:
            self.base_dir = offline_folder
            possible = [d for d in os.listdir(offline_folder) if d.startswith("offlinetab") and os.path.isdir(os.path.join(offline_folder, d))]
            self.extract_path = os.path.join(offline_folder, possible[0]) if possible else offline_folder
            
        self.dirs = {
            "multimediaE": os.path.join(self.base_dir, "multimediaE"),
            "videos": os.path.join(self.base_dir, "videos"),
            "books": os.path.join(self.base_dir, "books"),
            "simulation": os.path.join(self.base_dir, "simulation")
        }
        
        self.general_report = []
        self.content_report = [] 
        self.target_board = "cbse"
        self.target_language = "english"

    def reset_reports(self):
        self.general_report = []
        self.content_report = []

    def clear_previous_reports(self):
        """Removes existing report files in the script directory before starting."""
        reports_to_clear = [
            "general_errors.csv",
            "content_verification_report.csv",
            "content_verification_report.html",
            "filtered_verification_report.csv"
        ]
        print(f"\nCleaning up old reports in: {self.script_dir}")
        for report in reports_to_clear:
            filepath = os.path.join(self.script_dir, report)
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                    print(f"  - Deleted old {report}")
                except Exception as e:
                    print(f"  - Could not delete {report}: {e}")
        print("Cleanup complete.\n")

    def log_general(self, status, file_ref, message):
        self.general_report.append({"status": status, "file": file_ref, "message": message})
        print(f"[{status}] {file_ref}: {message}")

    def read_json(self, filepath):
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            self.log_general("FAIL", os.path.basename(filepath), f"JSON Parsing Error: {str(e)}")
            return None

    def run_pipeline(self):
        self.reset_reports()
        self.clear_previous_reports()

        lang_data = self.read_json(os.path.join(self.extract_path, "language.txt"))
        if not lang_data or self.target_board not in lang_data or self.target_language not in lang_data.get(self.target_board, {}):
            self.log_general("FAIL", "language.txt", f"Missing board '{self.target_board}' or language '{self.target_language}'")
            return

        classes_data = self.read_json(os.path.join(self.extract_path, "classes.txt"))
        if not classes_data or self.target_board not in classes_data or self.target_language not in classes_data[self.target_board]:
            self.log_general("FAIL", "classes.txt", f"Missing mappings for {self.target_board} -> {self.target_language}")
            return
        
        actual_classes = classes_data[self.target_board][self.target_language].keys()

        for cls in actual_classes:
            expected_filename = f"class{cls}{self.target_language}.txt"
            filepath = os.path.join(self.extract_path, expected_filename)
            
            if not os.path.exists(filepath):
                self.log_general("FAIL", expected_filename, "Class file missing from offline dump")
                continue
                
            self.verify_class_file(filepath, expected_filename)

        self.generate_reports()

    def verify_class_file(self, filepath, filename):
        data = self.read_json(filepath)
        if not data or self.target_board not in data or self.target_language not in data[self.target_board]:
            self.log_general("FAIL", filename, "Internal Board/Language verification failed")
            return

        core_content = data[self.target_board][self.target_language].get("core_content", {})
        
        for content_type, content_data in core_content.items():
            if content_type == "practice": continue 
            if content_type in CATEGORY_MAP:
                category = CATEGORY_MAP[content_type]
                target_dir_name = DIR_MAP[content_type]
                target_dir_path = self.dirs[target_dir_name]
                self.validate_content_links(content_data, filename, category, target_dir_path, target_dir_name)

    def validate_content_links(self, content_data, filename, category, target_dir_path, target_dir_name):
        if isinstance(content_data, dict) and "content" in content_data:
            subjects = content_data["content"]
        else:
            subjects = content_data
            
        if isinstance(subjects, list):
            self.extract_and_check(subjects, "Unknown_Chapter", filename, category, target_dir_path, target_dir_name)
            return

        if isinstance(subjects, dict):
            for subject_name, subject_data in subjects.items():
                if isinstance(subject_data, list):
                    self.extract_and_check(subject_data, subject_name, filename, category, target_dir_path, target_dir_name)
                    continue
                
                if isinstance(subject_data, dict):
                    topics = subject_data.get("topics", subject_data)
                    if isinstance(topics, list):
                        self.extract_and_check(topics, subject_name, filename, category, target_dir_path, target_dir_name)
                    elif isinstance(topics, dict):
                        for chapter_id, chapter_topics in topics.items():
                            self.extract_and_check(chapter_topics, chapter_id, filename, category, target_dir_path, target_dir_name)

    def extract_and_check(self, data_node, chapter_id, filename, category, target_dir_path, target_dir_name):
        if isinstance(data_node, list) and len(data_node) > 0 and data_node[0] is None:
            levels = data_node[1:] 
            for level_idx, level_data in enumerate(levels, start=1):
                if not level_data: continue
                if isinstance(level_data, dict):
                    for _, content_obj in level_data.items():
                        if isinstance(content_obj, dict):
                            self.check_file_existence(content_obj, chapter_id, filename, category, target_dir_path, target_dir_name)
                elif isinstance(level_data, list):
                    for content_obj in level_data:
                        if isinstance(content_obj, dict):
                            self.check_file_existence(content_obj, chapter_id, filename, category, target_dir_path, target_dir_name)
                            
        elif isinstance(data_node, list):
            for item in data_node:
                if isinstance(item, dict):
                    if "offlineLink" in item or "contentId" in item:
                        self.check_file_existence(item, chapter_id, filename, category, target_dir_path, target_dir_name)
                    elif "topics" in item:
                        self.extract_and_check(item["topics"], item.get("name", chapter_id), filename, category, target_dir_path, target_dir_name)
                    
        elif isinstance(data_node, dict):
             if "offlineLink" in data_node or "contentId" in data_node:
                 self.check_file_existence(data_node, chapter_id, filename, category, target_dir_path, target_dir_name)
             elif "topics" in data_node:
                 self.extract_and_check(data_node["topics"], data_node.get("name", chapter_id), filename, category, target_dir_path, target_dir_name)

    def is_file_playable(self, filepath, category):
        if not os.path.exists(filepath): return False
        try:
            if category in ["Videos", "Activity Videos"]:
                if not OPENCV_AVAILABLE: return os.path.getsize(filepath) > 1024
                
                cap = cv2.VideoCapture(filepath)
                if cap.isOpened():
                    ret, _ = cap.read()
                    cap.release()
                    if ret: return True

                key_str = os.getenv("SECRET_KEY")
                if key_str:
                    key = key_str.encode('utf-8')
                    with open(filepath, 'rb') as f:
                        data = f.read()
                    if len(data) >= 16:
                        iv = data[:16]
                        ciphertext = data[16:]
                        cipher = Cipher(algorithms.AES(key), modes.CTR(iv), backend=default_backend())
                        decryptor = cipher.decryptor()
                        decrypted = decryptor.update(ciphertext) + decryptor.finalize()
                        
                        # OpenCV requires a file handle; NamedTemporaryFile safely deletes it automatically (no .temp_decrypted folder)
                        with tempfile.NamedTemporaryFile(delete=False, suffix=".mp4") as tmp:
                            tmp.write(decrypted)
                            tmp_path = tmp.name
                            
                        cap2 = cv2.VideoCapture(tmp_path)
                        ret = False
                        if cap2.isOpened():
                            ret, _ = cap2.read()
                        cap2.release()
                        os.remove(tmp_path)
                        return ret
                return False
                
            elif category in ["Books", "Syllabus Books"]:
                with open(filepath, 'rb') as f:
                    header = f.read(5)
                    return header == b'%PDF-' or os.path.getsize(filepath) > 1024
                    
            elif category == "Simulation":
                with open(filepath, 'rb') as f:
                    content = f.read(500).lower()
                    return b'<html' in content or b'<!doctype' in content or os.path.getsize(filepath) > 50
        except Exception:
            return False
        return True

    def check_file_existence(self, content_obj, chapter_id, filename, category, target_dir_path, target_dir_name):
        offline_link = content_obj.get("offlineLink")
        content_id = content_obj.get("contentId", "Unknown")
        status = "FAIL"
        playable_status = "N/A"
        
        if offline_link:
            expected_media_path = os.path.join(target_dir_path, offline_link)
            if os.path.exists(expected_media_path):
                status = "PASS"

        if not offline_link or status == "FAIL":
            self.log_general("FAIL", filename, f"Missing [{category}] offlineLink for ID: {content_id}")
            playable_status = "False"
                
        elif status == "PASS":
            if self.is_file_playable(expected_media_path, category):
                playable_status = "True"
            else:
                playable_status = "False"
                self.log_general("FAIL", filename, f"Corrupted [{category}] File for ID: {content_id}")

        self.content_report.append({
            "board": self.target_board.upper(),
            "language": self.target_language.capitalize(),
            "category": category,
            "subject_name": content_obj.get("subjectName", "Unknown"),
            "class": content_obj.get("class", "Unknown"),
            "chapter_name": content_obj.get("topicName", "Unknown"), 
            "topic_name": content_obj.get("name", "Unknown"),
            "offline_link": offline_link if offline_link else "MISSING",
            "bt_level": str(content_obj.get("bt_level", "N/A")),
            "chapter_id": chapter_id,
            "unique_id": content_id,
            "found_status": status,
            "playable_status": playable_status,
            "_folder": target_dir_name 
        })

    def generate_reports(self):
        # Targeting script_dir instead of base_dir
        general_csv_path = os.path.join(self.script_dir, "general_errors.csv")
        with open(general_csv_path, mode='w', newline='', encoding='utf-8') as file:
            writer = csv.DictWriter(file, fieldnames=["status", "file", "message"])
            writer.writeheader()
            writer.writerows(self.general_report)

        content_csv_path = os.path.join(self.script_dir, "content_verification_report.csv")
        fieldnames = ["board", "language", "class", "category", "subject_name", "chapter_name", "topic_name", "offline_link", "bt_level", "chapter_id", "unique_id", "found_status", "playable_status"]
        
        with open(content_csv_path, mode='w', newline='', encoding='utf-8') as file:
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            for row in self.content_report:
                safe_row = {k: v for k, v in row.items() if k != '_folder'}
                writer.writerow(safe_row)

        html_path = os.path.join(self.script_dir, "content_verification_report.html")
        self.generate_html_report(html_path, fieldnames)
        
        print(f"\nValidation complete. Reports ready in: {self.script_dir}")

    def generate_html_report(self, filepath, headers):
        html_content = """
        <html>
        <head>
            <title>Content Verification Dashboard</title>
            <style>
                * { box-sizing: border-box; } 
                body { font-family: Arial, sans-serif; margin: 0; padding: 20px; background: #f9f9f9; width: 100vw; overflow-x: hidden; }
                h2 { color: #333; margin-top: 0; display: inline-block; }
                .dashboard-controls { margin-bottom: 20px; padding: 15px; background: #fff; border: 1px solid #ddd; border-radius: 8px; display: flex; gap: 15px; flex-wrap: wrap; align-items: center; width: 100%; }
                .dashboard-controls select { padding: 8px; font-size: 14px; border-radius: 4px; border: 1px solid #ccc; min-width: 150px; }
                
                .export-btn { background: #0070FF; color: white; border: none; padding: 10px 15px; border-radius: 4px; cursor: pointer; font-weight: bold; margin-left: auto; transition: 0.2s;}
                .export-btn:hover { background: #005bb5; }
                .revalidate-btn { background: #22C59B; color: white; border: none; padding: 10px 15px; border-radius: 4px; cursor: pointer; font-weight: bold; transition: 0.2s; margin-left: 10px;}
                .revalidate-btn:hover { background: #1b9c7b; }
                
                .table-container { width: 100%; overflow-x: auto; background: #fff; border: 1px solid #ddd; border-radius: 8px; }
                table { border-collapse: collapse; width: 100%; min-width: 1300px; font-size: 14px; background: #fff; }
                th, td { border: 1px solid #ddd; padding: 10px; text-align: left; white-space: nowrap; }
                th { background-color: #f2f2f2; position: sticky; top: 0; z-index: 10; }
                
                .pass { color: #15803d; font-weight: bold; }
                .fail { color: #b91c1c; font-weight: bold; }
                .na { color: gray; font-style: italic; }
                
                .play-link { cursor: pointer; color: #0070FF; text-decoration: none; padding: 4px 8px; border: 1px solid #0070FF; border-radius: 4px; display: inline-block; transition: 0.2s;}
                .play-link:hover { background: #0070FF; color: white; }
                
                /* Modal Styles */
                #mediaModal { display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.85); z-index: 1000; text-align: center; }
                #mediaModal .close { color: white; float: right; font-size: 40px; cursor: pointer; margin: 20px 40px; font-weight: bold; }
                #mediaModal .close:hover { color: #ff4d4d; }
                .modal-content-wrapper { display: flex; justify-content: center; align-items: center; height: 90%; }
                #videoPlayer { max-width: 80%; max-height: 80%; box-shadow: 0 0 20px rgba(0,0,0,0.5); background: black; display: none; }
                #docViewer { width: 80%; height: 90%; background: white; border: none; box-shadow: 0 0 20px rgba(0,0,0,0.5); display: none; }

                /* Fullscreen Loading Overlay */
                #loadingOverlay {
                    display: none; position: fixed; top: 0; left: 0; width: 100%; height: 100%;
                    background: rgba(255, 255, 255, 0.95); z-index: 9999;
                    flex-direction: column; justify-content: center; align-items: center;
                    text-align: center; font-family: Arial, sans-serif;
                }
                .spinner {
                    border: 8px solid #f3f3f3; border-top: 8px solid #0070FF; border-radius: 50%;
                    width: 60px; height: 60px; animation: spin 1s linear infinite; margin-bottom: 20px;
                }
                @keyframes spin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }
            </style>
            <script>
                function openViewer(url, category) {
                    var modal = document.getElementById('mediaModal');
                    var video = document.getElementById('videoPlayer');
                    var iframe = document.getElementById('docViewer');
                    
                    video.style.display = 'none';
                    iframe.style.display = 'none';
                    video.pause();
                    video.src = '';
                    iframe.src = '';

                    if (category === 'Videos' || category === 'Activity Videos') {
                        video.src = url;
                        video.style.display = 'block';
                        video.play();
                    } else {
                        iframe.src = url;
                        iframe.style.display = 'block';
                    }
                    modal.style.display = 'block';
                }

                function closeModal() {
                    document.getElementById('mediaModal').style.display = 'none';
                    document.getElementById('videoPlayer').pause();
                    document.getElementById('videoPlayer').src = '';
                    document.getElementById('docViewer').src = '';
                }

                function exportCSV() {
                    let table = document.getElementById("reportTable");
                    let rows = table.querySelectorAll("tr");
                    let csvContent = "";
                    
                    for (let i = 0; i < rows.length; i++) {
                        let row = rows[i];
                        if (window.getComputedStyle(row).display !== 'none') {
                            let rowArray = [];
                            let cols = row.querySelectorAll("td, th");
                            for (let j = 0; j < cols.length; j++) {
                                let txt = cols[j].innerText.trim();
                                if (txt === "True") txt = "True";
                                txt = txt.replace(/"/g, '""');
                                rowArray.push('"' + txt + '"');
                            }
                            csvContent += rowArray.join(",") + "\\n";
                        }
                    }
                    
                    let blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
                    let link = document.createElement("a");
                    link.href = URL.createObjectURL(blob);
                    link.setAttribute("download", "filtered_verification_report.csv");
                    document.body.appendChild(link);
                    link.click();
                    document.body.removeChild(link);
                }

                function triggerRevalidation() {
                    document.getElementById('loadingOverlay').style.display = 'flex';
                    fetch('/api/revalidate', { method: 'POST' })
                        .then(response => response.json())
                        .then(data => {
                            if(data.status === 'success') {
                                window.location.reload(); 
                            } else {
                                alert("Error during revalidation. Check server console.");
                                document.getElementById('loadingOverlay').style.display = 'none';
                            }
                        })
                        .catch(err => {
                            console.error(err);
                            alert("Network error during revalidation.");
                            document.getElementById('loadingOverlay').style.display = 'none';
                        });
                }

                let filterProps = [];
                let filterColsMap = {
                    0: "filterBoard", 1: "filterLang", 2: "filterClass", 3: "filterCat", 
                    4: "filterSubj", 5: "filterChap", 6: "filterTop",
                    11: "filterFound", 12: "filterPlayable"
                };
                let defaultTexts = {
                    0: "All Boards", 1: "All Languages", 2: "All Classes", 3: "All Categories",
                    4: "All Subjects", 5: "All Chapter Names", 6: "All Topic Names",
                    11: "All Found Status", 12: "All Playable Status"
                };
                let filterLevels = Object.keys(filterColsMap).map(Number).sort((a,b) => a-b);

                function initDashboard() {
                    let table = document.getElementById("reportTable");
                    let rows = table.getElementsByTagName("tr");

                    for (let i = 1; i < rows.length; i++) {
                        let cells = rows[i].getElementsByTagName("td");
                        if(cells.length > 0) {
                            let item = { row: rows[i] };
                            for(let colIndex in filterColsMap) {
                                let txt = cells[colIndex].textContent.trim();
                                item["_orig" + colIndex] = txt;
                                item[colIndex] = txt.toLowerCase();
                            }
                            filterProps.push(item);
                        }
                    }
                    applyFilters();
                }

                function applyFilters() {
                    let table = document.getElementById("reportTable");
                    table.style.display = 'none';
                    let vals = {};

                    for (let l_idx = 0; l_idx < filterLevels.length; l_idx++) {
                        let level = filterLevels[l_idx];
                        let selectObj = document.getElementById(filterColsMap[level]);
                        let currentVal = selectObj.value.toLowerCase();
                        
                        let validForThisLevel = new Map();
                        for (let i = 0; i < filterProps.length; i++) {
                            let f = filterProps[i];
                            let valid = true;
                            for (let p_idx = 0; p_idx < l_idx; p_idx++) {
                                let pr = filterLevels[p_idx];
                                if (vals[pr] && f[pr] !== vals[pr]) {
                                    valid = false;
                                    break;
                                }
                            }
                            if (valid) {
                                validForThisLevel.set(f[level], f["_orig" + level]);
                            }
                        }

                        let html = '<option value="">' + defaultTexts[level] + '</option>';
                        let uniquePairs = Array.from(validForThisLevel.entries()).sort((a,b) => a[1].localeCompare(b[1]));
                        
                        let valueRetained = false;
                        uniquePairs.forEach(pair => {
                            let valLower = pair[0];
                            let valOrig = pair[1];
                            let escapedVal = valOrig.replace(/"/g, '&quot;');
                            let sel = (valLower === currentVal) ? ' selected' : '';
                            if (valLower === currentVal) valueRetained = true;
                            html += '<option value="' + escapedVal + '"' + sel + '>' + escapedVal + '</option>';
                        });
                        selectObj.innerHTML = html;
                        vals[level] = valueRetained ? currentVal : "";
                    }

                    for (let i = 0; i < filterProps.length; i++) {
                        let f = filterProps[i];
                        let match = true;
                        for (let p_idx = 0; p_idx < filterLevels.length; p_idx++) {
                            let pr = filterLevels[p_idx];
                            if(vals[pr] && f[pr] !== vals[pr]) {
                                match = false;
                                break;
                            }
                        }
                        f.row.style.display = match ? "" : "none";
                    }
                    table.style.display = 'table';
                }

                window.onload = initDashboard;
            </script>
        </head>
        <body>
            <div id="loadingOverlay">
                <div class="spinner"></div>
                <h3>Revalidating Content...<br><small>Scanning all files and updating reports. This may take a minute.</small></h3>
            </div>

            <h2>Content Verification Dashboard</h2>
            
            <div class="dashboard-controls">
                <select id="filterBoard" onchange="applyFilters()"><option value="">All Boards</option></select>
                <select id="filterLang" onchange="applyFilters()"><option value="">All Languages</option></select>
                <select id="filterClass" onchange="applyFilters()"><option value="">All Classes</option></select>
                <select id="filterCat" onchange="applyFilters()"><option value="">All Categories</option></select>
                <select id="filterSubj" onchange="applyFilters()"><option value="">All Subjects</option></select>
                <select id="filterChap" onchange="applyFilters()"><option value="">All Chapter Names</option></select>
                <select id="filterTop" onchange="applyFilters()"><option value="">All Topic Names</option></select>
                <select id="filterFound" onchange="applyFilters()"><option value="">All Found Status</option></select>
                <select id="filterPlayable" onchange="applyFilters()"><option value="">All Playable Status</option></select>
                
                <button class="export-btn" onclick="exportCSV()">Download Filtered CSV</button>
                <button class="revalidate-btn" onclick="triggerRevalidation()">↻ Revalidate Content</button>
            </div>

            <div id="mediaModal">
                <span class="close" onclick="closeModal()" title="Close Viewer">&times;</span>
                <div class="modal-content-wrapper">
                    <video id="videoPlayer" controls></video>
                    <iframe id="docViewer"></iframe>
                </div>
            </div>

            <div class="table-container">
                <table id="reportTable">
                    <tr>
        """
        for header in headers:
            html_content += f"<th>{header.replace('_', ' ').title()}</th>"
        html_content += "</tr>"

        for row in self.content_report:
            html_content += "<tr>"
            
            offline_link = row.get("offline_link", "")
            target_folder = row.get("_folder", "")
            cat = row.get("category", "Unknown")
            
            file_url = f"{target_folder}/{offline_link}" if offline_link and offline_link != "MISSING" else ""

            for key in headers:
                val = row.get(key, "")
                
                if key == "playable_status":
                    if val == "True" and file_url:
                        html_content += f"<td class='pass'><span class='play-link' onclick='openViewer(\"{file_url}\", \"{cat}\")' title='Test File'>True</span></td>"
                    elif val == "False":
                        html_content += f"<td class='fail'>{val}</td>"
                    else:
                        html_content += f"<td class='na'>{val}</td>"
                        
                elif key == "found_status":
                    color_class = "pass" if val == "PASS" else "fail"
                    html_content += f"<td class='{color_class}'>{val}</td>"
                else:
                    html_content += f"<td>{val}</td>"
                    
            html_content += "</tr>"

        html_content += """
                </table>
            </div>
        </body>
        </html>
        """
        
        with open(filepath, "w", encoding="utf-8") as file:
            file.write(html_content)

if __name__ == "__main__":
    # 1. Establish the explicit script directory (where the tool is running from)
    SCRIPT_DIR = os.getcwd()
    
    root = tk.Tk()
    root.withdraw()
    print("Please select the 'offlinetab_PAL' or similar offline folder manually in the dialog...")
    offline_folder = filedialog.askdirectory(title="Locate offline folder (e.g., offlinetab_PAL)")
    
    if not offline_folder:
        print("No folder selected. Exiting.")
        sys.exit(0)

    # 2. Pass SCRIPT_DIR to the tool
    tool = ContentVerificationTool(offline_folder=offline_folder, script_dir=SCRIPT_DIR)
    
    for dir_path in tool.dirs.values():
        if not os.path.exists(dir_path):
            os.makedirs(dir_path)
            
    tool.run_pipeline()

    # DYNAMIC IN-MEMORY VIDEO STREAMING
    class DecryptingHandler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format, *args):
            pass 
            
        def do_POST(self):
            if self.path == '/api/revalidate':
                try:
                    print("\n[API] Revalidation Requested by Dashboard...")
                    tool.run_pipeline()
                    
                    self.send_response(200)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(b'{"status": "success"}')
                    print("[API] Revalidation Complete. Reloading Browser...")
                except Exception as e:
                    print(f"[API Error] Revalidation failed: {e}")
                    self.send_response(500)
                    self.send_header('Content-type', 'application/json')
                    self.end_headers()
                    self.wfile.write(b'{"status": "error"}')
                return
            super().do_POST()

        def do_GET(self):
            try:
                # 3. Intercept request for the HTML report (which now lives in SCRIPT_DIR, not base_dir)
                if self.path == '/' or self.path == '/content_verification_report.html':
                    html_path = os.path.join(tool.script_dir, "content_verification_report.html")
                    if os.path.exists(html_path):
                        with open(html_path, 'rb') as f:
                            content = f.read()
                        self.send_response(200)
                        self.send_header("Content-type", "text/html")
                        self.send_header("Content-Length", str(len(content)))
                        self.end_headers()
                        self.wfile.write(content)
                        return
                        
                # 4. Intercept MP4 requests and stream via in-memory buffer (No .temp_decrypted files)
                if ".mp4" in self.path.lower():
                    file_path = self.translate_path(self.path)
                    if os.path.exists(file_path):
                        with open(file_path, 'rb') as f:
                            header = f.read(12)
                        
                        # Normal MP4 detection (skip decryption if already plain video)
                        if b'ftyp' in header:
                            return super().do_GET()
                            
                        # Perform in-memory decryption
                        key_str = os.getenv("SECRET_KEY")
                        if key_str:
                            key = key_str.encode('utf-8')
                            with open(file_path, 'rb') as f:
                                data = f.read()
                            if len(data) >= 16:
                                iv = data[:16]
                                ciphertext = data[16:]
                                cipher = Cipher(algorithms.AES(key), modes.CTR(iv), backend=default_backend())
                                decryptor = cipher.decryptor()
                                decrypted = decryptor.update(ciphertext) + decryptor.finalize()
                                
                                # Process HTTP 206 Partial Content automatically from memory buffer
                                file_size = len(decrypted)
                                range_header = self.headers.get('Range')
                                
                                if range_header:
                                    range_match = re.match(r'bytes=(\d+)-(\d*)', range_header)
                                    if range_match:
                                        start = int(range_match.group(1))
                                        end_str = range_match.group(2)
                                        end = int(end_str) if end_str else file_size - 1
                                        length = end - start + 1
                                        
                                        self.send_response(206)
                                        self.send_header("Content-type", "video/mp4")
                                        self.send_header("Accept-Ranges", "bytes")
                                        self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                                        self.send_header("Content-Length", str(length))
                                        self.end_headers()
                                        self.wfile.write(decrypted[start:end+1])
                                        return
                                
                                # Send standard 200 response if no range requested
                                self.send_response(200)
                                self.send_header("Content-type", "video/mp4")
                                self.send_header("Accept-Ranges", "bytes")
                                self.send_header("Content-Length", str(file_size))
                                self.end_headers()
                                self.wfile.write(decrypted)
                                return
                                
                # Standard routing for everything else (.pdf, static files, etc)
                return super().do_GET()
                
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                pass

    os.chdir(tool.base_dir)

    PORT = 8000
    print(f"\nStarting local HTTP server on port {PORT} for dashboard and native streaming...")

    try:
        from http.server import ThreadingHTTPServer
        ServerClass = ThreadingHTTPServer
    except ImportError:
        class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
        ServerClass = ThreadingHTTPServer

    def open_browser():
        webbrowser.open(f"http://localhost:{PORT}/content_verification_report.html")

    try:
        with ServerClass(("", PORT), DecryptingHandler) as httpd:
            threading.Timer(0.5, open_browser).start()
            httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nServer shut down gracefully.")
        sys.exit(0)