import math


def dewpoint_c(temp_c, relative_humidity):
    gamma = math.log(relative_humidity / 100) + 17.62 * temp_c / (243.12 + temp_c)
    return 243.12 * gamma / (17.62 - gamma)


def encode(row, target_pressure_kpa):
    temp = row["temp_c"]
    humidity = row["relative_humidity"]
    pressure_ratio = row["pressure_kpa"] / target_pressure_kpa
    return (temp, humidity, temp - dewpoint_c(temp, humidity), pressure_ratio)
