/** 명세 4-10의 시각 형식. 자정은 00:00, 정오는 12:00이다. */
export const isClockTime = (text: string) => /^([01]\d|2[0-3]):[0-5]\d$/.test(text);
