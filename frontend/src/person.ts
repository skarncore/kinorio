const MONTHS = [
  "января",
  "февраля",
  "марта",
  "апреля",
  "мая",
  "июня",
  "июля",
  "августа",
  "сентября",
  "октября",
  "ноября",
  "декабря",
];

function parseIsoDate(value: string | null): {
  year: number;
  month: number;
  day: number;
} | null {
  if (!value) return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return null;
  return {
    year: Number(match[1]),
    month: Number(match[2]),
    day: Number(match[3]),
  };
}

export function formatPersonDate(value: string | null): string {
  if (!value) return "";
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return value;
  const month = MONTHS[Number(match[2]) - 1];
  return month ? `${Number(match[3])} ${month} ${match[1]}` : value;
}

export function yearsLabel(age: number): string {
  const mod10 = age % 10;
  const mod100 = age % 100;
  let word = "лет";
  if (mod10 === 1 && mod100 !== 11) {
    word = "год";
  } else if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) {
    word = "года";
  }
  return `${age} ${word}`;
}

/**
 * «30 лет» для живого человека, «умер в 58 лет» — для умершего.
 * Для неполной даты (только год) возраст не считается.
 */
export function ageLabel(
  birthday: string | null,
  deathday: string | null,
  now: Date = new Date(),
): string {
  const birth = parseIsoDate(birthday);
  if (!birth) return "";
  const end = deathday
    ? parseIsoDate(deathday)
    : { year: now.getFullYear(), month: now.getMonth() + 1, day: now.getDate() };
  if (!end) return "";
  let age = end.year - birth.year;
  if (end.month < birth.month || (end.month === birth.month && end.day < birth.day)) {
    age -= 1;
  }
  if (age < 0) return "";
  return deathday ? `умер в ${yearsLabel(age)}` : yearsLabel(age);
}
