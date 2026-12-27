/*
 * camfind_box.ino - Enhanced 2-Way Arduino Uno sketch for CamFind Drop Box
 *
 * Wiring:
 * - 16x2 LCD: RS=12, E=11, D4=10, D5=9, D6=8, D7=7 (+ 10kOhm Pot on V0)
 * - 4x4 Keypad: Rows = 6, 5, 4, 3 | Cols = 2, A0, A1, A2
 * - Buttons: Red LOST = A3, Green FOUND = A4 (internal INPUT_PULLUP)
 * - LEDs (with 220Ohm resistors): Red = A5, Green = 13
 *
 * 3 Modes:
 * 1. Green FOUND button: Item (1-5) -> Hidden Zone (1-5) -> #
 * 2. Red LOST button:    Item (1-5) -> Hidden Zone (1-5) -> Roll No. (3-8 chars) -> #
 * 3. Press 'C' key:      4-digit Pickup Code -> # -> Green LED if valid!
 */

#include <LiquidCrystal.h>
#include <Keypad.h>

LiquidCrystal lcd(12, 11, 10, 9, 8, 7);

const byte ROWS = 4;
const byte COLS = 4;
char keys[ROWS][COLS] = {
  {'1', '2', '3', 'A'},
  {'4', '5', '6', 'B'},
  {'7', '8', '9', 'C'},
  {'*', '0', '#', 'D'}
};

byte rowPins[ROWS] = {6, 5, 4, 3};
byte colPins[COLS] = {2, A0, A1, A2};
Keypad keypad = Keypad(makeKeymap(keys), rowPins, colPins, ROWS, COLS);

const int BTN_LOST  = A3;
const int BTN_FOUND = A4;
const int LED_RED   = A5;
const int LED_GREEN = 13;

String mode = "";        // "FOUND", "LOST", or "COLLECT"
int step = 0;            // 1=Item, 2=Zone, 3=Roll (LOST only)
String itemCode = "";
String zoneCode = "";
String inputBuf = "";

String zoneLabel(String code) {
  if (code == "1") return "1:Library";
  if (code == "2") return "2:Canteen";
  if (code == "3") return "3:Main Blk";
  if (code == "4") return "4:Lab";
  if (code == "5") return "5:Classroom";
  return code;
}

void showNotice(String line1, String line2, unsigned long waitMs) {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print(line1);
  lcd.setCursor(0, 1);
  lcd.print(line2);
  delay(waitMs);
}

void showWelcome() {
  mode = "";
  step = 0;
  itemCode = "";
  zoneCode = "";
  inputBuf = "";
  digitalWrite(LED_RED, LOW);
  digitalWrite(LED_GREEN, LOW);
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("CAMFIND DROP BOX");
  lcd.setCursor(0, 1);
  lcd.print("FND/LST | C=Pick");
}

void showStepPrompt() {
  lcd.clear();
  if (mode == "COLLECT") {
    lcd.setCursor(0, 0);
    lcd.print("PICKUP CODE + #");
    lcd.setCursor(0, 1);
    lcd.print("Code: " + inputBuf);
    return;
  }

  if (step == 1) {
    lcd.setCursor(0, 0);
    lcd.print(mode + ": Item 1-5");
    lcd.setCursor(0, 1);
    lcd.print("1Pn2Tc3Bt4ID 5Ot");
  } else if (step == 2) {
    lcd.setCursor(0, 0);
    if (mode == "FOUND" && zoneCode.length() > 0) {
      lcd.print("Zone:" + zoneLabel(zoneCode));
      lcd.setCursor(0, 1);
      lcd.print("#=Send | *=Back");
    } else {
      lcd.print("Zone? 1Lb 2Cn");
      lcd.setCursor(0, 1);
      lcd.print("3Mn 4Lab 5Cls");
    }
  } else if (step == 3) {
    lcd.setCursor(0, 0);
    lcd.print("Roll No. + #");
    lcd.setCursor(0, 1);
    lcd.print("Roll: " + inputBuf);
  }
}

String readSerialReply(unsigned long timeoutMs) {
  unsigned long start = millis();
  String reply = "";
  while (millis() - start < timeoutMs) {
    if (Serial.available() > 0) {
      reply = Serial.readStringUntil('\n');
      reply.trim();
      if (reply.length() > 0) break;
    }
  }
  return reply;
}

void handleDropResponse() {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("Syncing Portal..");
  String reply = readSerialReply(4500);

  if (reply.startsWith("MATCH|")) {
    String detail = reply.substring(6);
    if (detail.length() > 16) detail = detail.substring(0, 16);
    digitalWrite(LED_GREEN, HIGH);
    digitalWrite(LED_RED, LOW);
    showNotice("MATCH FOUND!", detail, 4500);
  } else if (reply.startsWith("OK|")) {
    String ref = reply.substring(3);
    if (ref.length() > 16) ref = ref.substring(0, 16);
    showNotice(mode + " PUBLISHED!", ref, 2800);
  } else {
    digitalWrite(LED_RED, HIGH);
    showNotice("PORTAL OFFLINE?", "Check USB Bridge", 2500);
  }
  showWelcome();
}

void handleVerifyResponse() {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("Checking code...");
  String reply = readSerialReply(4500);

  if (reply.startsWith("OK|")) {
    String itemName = reply.substring(3);
    if (itemName.length() > 16) itemName = itemName.substring(0, 16);
    digitalWrite(LED_GREEN, HIGH);
    digitalWrite(LED_RED, LOW);
    showNotice("VALID! TAKE ITEM", itemName, 4000);
  } else {
    digitalWrite(LED_RED, HIGH);
    digitalWrite(LED_GREEN, LOW);
    showNotice("INVALID CODE!", "Check & try C", 3000);
  }
  showWelcome();
}

void setup() {
  Serial.begin(9600);
  pinMode(BTN_LOST, INPUT_PULLUP);
  pinMode(BTN_FOUND, INPUT_PULLUP);
  pinMode(LED_RED, OUTPUT);
  pinMode(LED_GREEN, OUTPUT);

  lcd.begin(16, 2);
  showWelcome();
}

void loop() {
  if (digitalRead(BTN_LOST) == LOW) {
    delay(40);
    if (digitalRead(BTN_LOST) == LOW) {
      mode = "LOST";
      step = 1;
      itemCode = "";
      zoneCode = "";
      inputBuf = "";
      digitalWrite(LED_RED, HIGH);
      digitalWrite(LED_GREEN, LOW);
      showStepPrompt();
      while (digitalRead(BTN_LOST) == LOW) delay(20);
    }
  }

  if (digitalRead(BTN_FOUND) == LOW) {
    delay(40);
    if (digitalRead(BTN_FOUND) == LOW) {
      mode = "FOUND";
      step = 1;
      itemCode = "";
      zoneCode = "";
      inputBuf = "";
      digitalWrite(LED_RED, LOW);
      digitalWrite(LED_GREEN, HIGH);
      showStepPrompt();
      while (digitalRead(BTN_FOUND) == LOW) delay(20);
    }
  }

  char key = keypad.getKey();
  if (!key) return;

  if (key == 'C') {
    mode = "COLLECT";
    step = 0;
    inputBuf = "";
    digitalWrite(LED_RED, LOW);
    digitalWrite(LED_GREEN, LOW);
    showStepPrompt();
    return;
  }

  if (mode == "") {
    showNotice("Press FOUND/LOST", "or C for Pickup!", 1300);
    showWelcome();
    return;
  }

  if (key == '*') {
    if (mode == "COLLECT") {
      if (inputBuf.length() > 0) inputBuf.remove(inputBuf.length() - 1);
      else { showWelcome(); return; }
    } else if (step == 3 && inputBuf.length() > 0) {
      inputBuf.remove(inputBuf.length() - 1);
    } else if (step == 2 && mode == "FOUND" && zoneCode.length() > 0) {
      zoneCode = "";
    } else if (step > 1) {
      step--;
      if (step == 1) itemCode = "";
      if (step == 2) zoneCode = "";
    } else {
      showWelcome();
      return;
    }
    showStepPrompt();
    return;
  }

  if (key == '#') {
    if (mode == "COLLECT") {
      if (inputBuf.length() != 4) {
        showNotice("Enter 4 digits!", "Try again...", 1100);
        showStepPrompt();
        return;
      }
      Serial.println("VERIFY|" + inputBuf);
      handleVerifyResponse();
      return;
    }

    if (mode == "FOUND" && step == 2 && zoneCode.length() > 0) {
      Serial.println("DROP|FOUND|" + itemCode + "|" + zoneCode);
      handleDropResponse();
      return;
    }

    if (mode == "LOST" && step == 3) {
      if (inputBuf.length() < 3) {
        showNotice("Need 3+ chars!", "Enter Roll No.", 1100);
        showStepPrompt();
        return;
      }
      Serial.println("DROP|LOST|" + itemCode + "|" + zoneCode + "|" + inputBuf);
      handleDropResponse();
      return;
    }
    return;
  }

  if (mode == "COLLECT") {
    if (inputBuf.length() < 4 && key >= '0' && key <= '9') {
      inputBuf += key;
      showStepPrompt();
    }
    return;
  }

  if (step == 1 && key >= '1' && key <= '5') {
    itemCode = String(key);
    step = 2;
    showStepPrompt();
    return;
  }

  if (step == 2 && key >= '1' && key <= '5') {
    zoneCode = String(key);
    if (mode == "LOST") {
      step = 3;
      inputBuf = "";
    }
    showStepPrompt();
    return;
  }

  if (mode == "LOST" && step == 3 && inputBuf.length() < 8) {
    if ((key >= '0' && key <= '9') || (key >= 'A' && key <= 'D')) {
      inputBuf += key;
      showStepPrompt();
    }
  }
}
