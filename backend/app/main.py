class MarketStructureRequest(BaseModel):
 high: list[float] = Field(min_length=3, max_length=10000)
 low: list[float] = Field(min_length=3, max_length=10000)
 close: list[float] = Field(min_length=3, max_length=10000)
 swing_length: int = Field(default=3, ge=1, le=100)

 @model_validator(mode="after")
 def validate_equal_lengths(self):
  lengths = (len(self.high), len(self.low), len(self.close))
  if len(set(lengths)) != 1:
   raise ValueError("high, low, and close must have equal lengths")
  return self
