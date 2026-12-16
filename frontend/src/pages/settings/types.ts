export interface Draft {
  url: string;
  key: string;
  web_username: string;
  web_password: string;
}

export interface IndexerDraft {
  username: string;
  password: string;
  enable: boolean;
}

export interface IptvDraft {
  playlist_url: string;
  epg_url: string;
  catalog_enabled: boolean;
}
