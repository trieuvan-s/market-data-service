// import_amibroker.js  -  Nạp CSV vào AmiBroker qua OLE (không cần mở GUI thủ công).
// Chạy:  cscript //nologo import_amibroker.js  ["E:\\duong-dan\\den\\Database"]
//   - Nếu truyền đường dẫn DB -> LoadDatabase trước rồi import.
//   - Nếu KHÔNG truyền -> import vào database đang active của AmiBroker.
//
// Import type 0 = ASCII, dùng file định nghĩa vnd.format sinh bởi fetch_vnd.py.

var HERE = (function () {
  var p = WScript.ScriptFullName;
  return p.substring(0, p.lastIndexOf("\\"));
})();

var EXPORT = HERE + "\\..\\..\\export";
var CSV    = EXPORT + "\\amibroker_import.csv";
var FORMAT = EXPORT + "\\vnd.format";

var fso = new ActiveXObject("Scripting.FileSystemObject");
if (!fso.FileExists(CSV))    { WScript.Echo("[LOI] Khong thay CSV: " + CSV);  WScript.Quit(2); }
if (!fso.FileExists(FORMAT)) { WScript.Echo("[LOI] Khong thay format: " + FORMAT); WScript.Quit(2); }

var AB;
try {
  AB = new ActiveXObject("Broker.Application");
} catch (e) {
  WScript.Echo("[LOI] Khong khoi tao duoc Broker.Application. AmiBroker da cai chua?");
  WScript.Quit(3);
}

var dbPath = (WScript.Arguments.length > 0) ? WScript.Arguments(0) : "";
if (dbPath.length > 0) {
  WScript.Echo("LoadDatabase: " + dbPath);
  if (!AB.LoadDatabase(dbPath)) {
    WScript.Echo("[LOI] LoadDatabase that bai: " + dbPath);
    WScript.Quit(4);
  }
}

WScript.Echo("Import ASCII: " + CSV);
AB.Import(0, CSV, FORMAT);   // 0 = ASCII
AB.RefreshAll();
AB.SaveDatabase();
WScript.Echo("[OK] Da import va luu database.");
