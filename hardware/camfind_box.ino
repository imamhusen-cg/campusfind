/*
 * camfind_box.ino - Arduino Uno sketch for the CamFind Lost & Found Drop Box
 *
 * Hardware components:
 * - Arduino Uno
 * - 16x2 LCD Display (RS=12, E=11, D4=10, D5=9, D6=8, D7=7) + 10kOhm Potentiometer on V0
 * - 4x4 Matrix Keypad (Rows: 6, 5, 4, 3 | Cols: 2, A0, A1, A2)
 * - 2 Push Buttons (LOST = A3, FOUND = A4, internal INPUT_PULLUP)
 * - 2 LEDs with 220Ohm Resistors (Red = A5, Green = 13)
 *
 * Note: Standalone physical prototype (no Wi-Fi). Admin checks the dropped note
 * and enters the keypad code + details into the CamFind website.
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

String mode = "";
String itemCode = "";

void showWelcome() {
  mode = "";
  itemCode = "";
  digitalWrite(LED_RED, LOW);
  digitalWrite(LED_GREEN, LOW);
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("WELCOME TO");
  lcd.setCursor(0, 1);
  lcd.print("CAMFIND! L / F?");
}

void showEntryScreen() {
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print(mode + " | *=Clr #=OK");
  lcd.setCursor(0, 1);
  lcd.print("Code: " + itemCode);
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
    mode = "LOST";
    digitalWrite(LED_RED, HIGH);
    digitalWrite(LED_GREEN, LOW);
    showEntryScreen();
    delay(250);
  }

  if (digitalRead(BTN_FOUND) == LOW) {
    mode = "FOUND";
    digitalWrite(LED_RED, LOW);
    digitalWrite(LED_GREEN, HIGH);
    showEntryScreen();
    delay(250);
  }

  char key = keypad.getKey();
  if (key) {
    if (mode == "") {
      lcd.clear();
      lcd.setCursor(0, 0);
      lcd.print("Press LOST or");
      lcd.setCursor(0, 1);
      lcd.print("FOUND first!");
      delay(1200);
      showWelcome();
      return;
    }

    if (key == '*') {
      if (itemCode.length() > 0) {
        itemCode.remove(itemCode.length() - 1);
      }
      showEntryScreen();
    } else if (key == '#') {
      if (itemCode.length() == 0) {
        itemCode = "0000";
      }
      Serial.println("SUBMITTED -> Type: " + mode + " | Code: " + itemCode);
      lcd.clear();
      lcd.setCursor(0, 0);
      lcd.print(mode + " #" + itemCode);
      lcd.setCursor(0, 1);
      lcd.print("Drop note in box");
      delay(3000);
      showWelcome();
    } else if (itemCode.length() < 8) {
      itemCode += key;
      showEntryScreen();
    }
  }
}
