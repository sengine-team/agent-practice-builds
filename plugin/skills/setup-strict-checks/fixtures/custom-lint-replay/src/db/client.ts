export type Db = {
  query(sql: string): string[];
};

export const db: Db = {
  query(_sql: string): string[] {
    return [];
  },
};
